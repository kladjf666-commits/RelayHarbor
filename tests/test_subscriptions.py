"""T04 local snapshots and ConfigSession preflight/rollback tests."""
import hashlib
from pathlib import Path
import socket
import struct
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared')]
import config_model
import core_api
import core_host
import subscriptions
import test_core_api as t03



def own_listeners(pid):
    ports = set()
    for _, address, local_port, _, _, owner in core_host._tcp_rows(
            core_host._TCP_TABLE_OWNER_PID_LISTENER):
        if owner == pid and address == b'\x7f\x00\x00\x01':
            ports.add(struct.unpack('!H', local_port)[0])
    return ports


def service_model(parsed):
    return config_model.normalize(parsed)


def proxy(name, port):
    return {'name': name, 'type': 'http', 'server': '127.0.0.1', 'port': port}


def valid_parsed(group='Select'):
    return {
        'proxies': [proxy('A', 39002), proxy('B', 39003)],
        'proxy-groups': [
            {'name': group, 'type': 'select', 'proxies': ['A', 'B', 'DIRECT']},
            {'name': 'Auto', 'type': 'select', 'include-all': True},
        ],
        'sub-rules': {
            'Sub': ['DOMAIN,sub.invalid,REJECT', 'MATCH,' + group],
        },
        'rules': [
            'SUB-RULE,(NETWORK,TCP),Sub',
            'AND,((NETWORK,TCP),(DST-PORT,443)),' + group,
            'DOMAIN,blocked.invalid,REJECT',
            'DOMAIN,noresolve.invalid,' + group + ',no-resolve',
            'MATCH,' + group,
        ],
    }


class Snapshot(unittest.TestCase):
    def test_local_snapshot_is_read_only(self):
        with t03.workspace(self) as tmp:
            path = Path(tmp) / 'sub.yaml'
            raw = b'proxies: []\n'
            path.write_bytes(raw)
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            snapshot = subscriptions.read_snapshot(path)
            self.assertEqual(snapshot.data, raw)
            self.assertEqual(snapshot.sha256, before)
            self.assertEqual(snapshot.size, len(raw))
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
            t03.record('T04-source.json', {
                'sha256': snapshot.sha256, 'size': snapshot.size,
                'file_unchanged': True})

    def test_remote_source_is_rejected_without_network(self):
        sentinel = t03.counter()
        self.addCleanup(t03.close_server, sentinel)
        source = 'http://127.0.0.1:{}/subscription.yaml'.format(
            sentinel.server_address[1])
        with self.assertRaises(config_model.ConfigError) as raised:
            subscriptions.read_snapshot(source)
        self.assertEqual(raised.exception.code, 'remote_source')
        time.sleep(0.1)
        self.assertEqual(sentinel.hits, [])
        t03.record('T04-B-remote-source.json', {
            'code': raised.exception.code, 'sentinel_connections': len(sentinel.hits)})

    def test_load_local_yaml_preserves_source_and_compiles_twice(self):
        with t03.workspace(self) as tmp:
            path = Path(tmp) / 'sub.yaml'
            raw = ('proxies:\n'
                   "- name: A\n  type: http\n  server: 127.0.0.1\n  port: 39002\n"
                   'proxy-groups:\n'
                   "- name: Select\n  type: select\n  proxies: [A, DIRECT]\n"
                   'rules:\n- MATCH,Select\n').encode('utf-8')
            path.write_bytes(raw)
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            subscription = subscriptions.load_local(path)
            self.assertEqual(subscription.snapshot.data, raw)
            self.assertEqual(subscription.snapshot.sha256, before)
            first = subscription.runtime(18090)
            second = subscription.runtime(18090)
            self.assertEqual(first, second)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
            t03.record('T04-A-source.json', {
                'source_sha256': before, 'compiled_twice_equal': True,
                'source_file_unchanged': True})

    @patch.object(config_model, 'yaml', None)
    def test_missing_parser_fails_closed_and_preserves_source(self):
        with t03.workspace(self) as tmp:
            path = Path(tmp) / 'sub.yaml'
            raw = b'proxies: []\n'
            path.write_bytes(raw)
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            with self.assertRaises(config_model.ParserUnavailable):
                subscriptions.load_local(path)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
            t03.record('T04-parser-missing.json', {
                'code': 'parser_unavailable', 'source_unchanged': True})


@t03.skip_without_candidate
class RuntimeSession(unittest.TestCase):
    def start(self, tmp):
        host = core_host.CoreHost(
            str(t03.CANDIDATE), t03.CANDIDATE_SHA256, t03.CANDIDATE_VERSION,
            work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
        host.start()
        self.addCleanup(host.stop)
        return host

    def test_preflight_rejects_and_final_readback(self):
        with t03.workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            session = subscriptions.ConfigSession(host, api)
            model = service_model(valid_parsed())
            target = t03.counter()
            self.addCleanup(t03.close_server, target)
            target_port = target.server_address[1]
            pre = session.preflight(model)
            self.assertEqual(pre.rules[0]['type'].lower(), 'match')
            self.assertEqual(pre.rules[0]['proxy'], 'REJECT')
            self.assertEqual(pre.groups['Select']['all'], ['A', 'B', 'DIRECT'])
            self.assertEqual(pre.groups['Auto']['all'], ['A', 'B'])
            request = ('GET http://127.0.0.1:{}/probe HTTP/1.1\r\nHost: 127.0.0.1:{}\r\n'
                       'Connection: close\r\n\r\n').format(target_port, target_port).encode('ascii')
            with socket.create_connection(('127.0.0.1', host.port), timeout=3) as client:
                client.sendall(request)
                client.settimeout(3)
                response = client.recv(4096)
            self.assertNotEqual(response[:12], b'HTTP/1.1 200')
            self.assertEqual(target.hits, [])
            active = session.commit(model, pre, selections={'Select': 'A', 'Auto': 'A'})
            self.assertEqual(active.groups['Select']['now'], 'A')
            self.assertEqual(active.groups['Auto']['now'], 'A')
            self.assertEqual([rule['proxy'] for rule in active.rules],
                             ['Sub', 'Select', 'REJECT', 'Select', 'Select'])
            self.assertEqual([rule['type'].lower() for rule in active.rules],
                             ['subrules', 'and', 'domain', 'domain', 'match'])
            self.assertEqual(api.configs()['mode'], 'rule')
            t03.record('T04-C-session.json', {
                'preflight_rules': pre.rules,
                'preflight_groups': {'Select': pre.groups['Select']['all'],
                                     'Auto': pre.groups['Auto']['all']},
                'preflight_rejected_request': True,
                'preflight_target_connections': len(target.hits),
                'final_rule_targets': [rule['proxy'] for rule in active.rules],
                'final_rule_types': [rule['type'] for rule in active.rules],
                'final_selections': {'Select': active.groups['Select']['now'],
                                     'Auto': active.groups['Auto']['now']},
                'mode': api.configs()['mode']})

    def test_invalid_injections_leave_active_config_unchanged(self):
        with t03.workspace(self) as tmp:
            root = Path(tmp)
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            session = subscriptions.ConfigSession(host, api)
            model = service_model(valid_parsed())
            session.apply(model, selections={'Select': 'A', 'Auto': 'A'})
            before_groups = api.groups()
            before_rules = api.rules()
            before_listeners = own_listeners(host.pid)
            sentinel = t03.counter()
            self.addCleanup(t03.close_server, sentinel)
            absent = root / 'should-not-exist'
            bad_remote = valid_parsed()
            bad_remote['proxy-providers'] = {
                'Remote': {'type': 'http',
                           'url': 'http://127.0.0.1:{}/provider.yaml'.format(
                               sentinel.server_address[1])}}
            bad_fields = valid_parsed()
            bad_fields['mixed-port'] = 7890
            bad_fields['tun'] = {'enable': True}
            bad_fields['external-ui'] = str(absent)
            for parsed in (bad_remote, bad_fields):
                with self.assertRaises(config_model.ConfigError):
                    config_model.normalize(parsed)
            time.sleep(0.1)
            self.assertEqual(sentinel.hits, [])
            self.assertFalse(absent.exists())
            self.assertEqual(api.groups(), before_groups)
            self.assertEqual(api.rules(), before_rules)
            self.assertEqual(api.configs()['mixed-port'], host.port)
            self.assertEqual(own_listeners(host.pid), before_listeners)
            t03.record('T04-B-injection.json', {
                'remote_provider_connections': len(sentinel.hits),
                'arbitrary_path_created': absent.exists(),
                'active_groups_unchanged': True, 'active_rules_unchanged': True,
                'mixed_port_unchanged': True,
                'listeners_before': sorted(before_listeners),
                'listeners_after': sorted(own_listeners(host.pid))})

    def test_failed_commit_restores_last_confirmed_config(self):
        with t03.workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            session = subscriptions.ConfigSession(host, api)
            first = service_model(valid_parsed())
            session.apply(first, selections={'Select': 'A', 'Auto': 'A'})
            active_before = api.rules()
            groups_before = api.groups()
            second = service_model(valid_parsed(group='Select2'))
            original = api.load_config
            calls = []

            def flaky(payload, force=False):
                calls.append(payload)
                if len(calls) == 2:
                    raise core_api.ControllerResponseError('injected final failure', status=500)
                return original(payload, force=force)

            api.load_config = flaky
            try:
                with self.assertRaises(core_api.ControllerResponseError):
                    session.apply(second, selections={'Select2': 'A', 'Auto': 'A'})
            finally:
                api.load_config = original
            restored_groups = api.groups()
            restored_rules = api.rules()
            self.assertEqual(restored_groups, groups_before)
            self.assertEqual(restored_rules, active_before)
            self.assertEqual(len(calls), 3)
            self.assertIn('Select', restored_groups)
            self.assertNotIn('Select2', restored_groups)
            t03.record('T04-C-rollback.json', {
                'load_calls': len(calls), 'restored_groups_match': True,
                'restored_rules_match': True, 'restored_group_names': sorted(restored_groups)})

    def test_invalid_model_rejects_before_core_change(self):
        with t03.workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            session = subscriptions.ConfigSession(host, api)
            model = service_model(valid_parsed())
            session.apply(model, selections={'Select': 'A', 'Auto': 'A'})
            before = api.rules()
            bad = valid_parsed()
            bad['rules'] = ['DOMAIN,x.invalid,Missing', 'MATCH,Select']
            with self.assertRaises(config_model.ConfigError):
                service_model(bad)
            self.assertEqual(api.rules(), before)
            t03.record('T04-C-invalid-preserves.json', {
                'invalid_rejected': True, 'active_rules_unchanged': True})

    def test_yaml_real_core_second_choice_and_verified_rollback(self):
        with t03.workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host)
            session = subscriptions.ConfigSession(host, api)
            source = Path(tmp) / 'local.yaml'
            source.write_text('''proxies:
- {name: A, type: http, server: 127.0.0.1, port: 39002}
- {name: B, type: http, server: 127.0.0.1, port: 39003}
proxy-providers:
  Pool:
    type: inline
    payload: [{name: P, type: http, server: 127.0.0.1, port: 39004}]
proxy-groups:
- {name: 手动, type: select, proxies: [A, B]}
- {name: 全部, type: select, include-all: true}
sub-rules:
  Inner: ["DOMAIN,blocked.invalid,REJECT", "MATCH,手动"]
  Outer: ["SUB-RULE,(NETWORK,TCP),Inner", "MATCH,手动"]
rules:
- SUB-RULE,(NETWORK,TCP),Outer
- IP-CIDR6,::1/128,DIRECT,no-resolve
- MATCH,手动
''', encoding='utf-8')
            sub = subscriptions.load_local(source)
            result = session.apply(sub.model, selections={'手动': 'B'})
            self.assertEqual(result.preflight.groups['手动']['now'], 'B')
            self.assertEqual(result.groups['手动']['now'], 'B')
            self.assertEqual(result.groups['全部']['all'], ['A', 'B', 'P'])
            self.assertEqual(source.read_bytes(), sub.snapshot.data)
            model = service_model(valid_parsed())
            pre = session.preflight(model)
            model.rules[-1] = 'MATCH,DIRECT'
            with self.assertRaises(config_model.ConfigError) as error:
                session.commit(model, pre)
            self.assertEqual(error.exception.code, 'stale')
            self.assertEqual(api.groups()['手动']['now'], 'B')
            self.assertEqual(api.rules(), result.rules)
            with self.assertRaises(config_model.ConfigError):
                session.commit(sub.model, pre)
            self.assertIsNone(session.preflight_result)
            t03.record('T04-C-yaml.json', {'selected': 'B', 'rollback_selected': 'B',
                                          'members': result.groups['全部']['all'],
                                          'source_unchanged': True, 'stale_rejected': True})

    def test_mismatched_rollback_readback_returns_to_deny(self):
        with t03.workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host)
            session = subscriptions.ConfigSession(host, api)
            session.apply(service_model(valid_parsed()))
            session.preflight(service_model(valid_parsed('Next')))
            # Simulate a success response with no actual restoration.
            with patch.object(api, 'load_config', return_value=None):
                with self.assertRaises(config_model.ConfigError) as error:
                    session.discard()
            self.assertEqual(error.exception.code, 'rollback')
            self.assertEqual([r['proxy'] for r in api.rules()], ['REJECT'])
            self.assertIsNone(session.preflight_result)

    def test_preflight_never_probes_health_url(self):
        with t03.workspace(self) as tmp:
            sentinel = t03.counter()
            self.addCleanup(t03.close_server, sentinel)
            host = self.start(tmp)
            api = core_api.CoreAPI(host)
            session = subscriptions.ConfigSession(host, api)
            data = valid_parsed()
            data['proxy-groups'][1].update(type='url-test', interval=1,
                url='http://127.0.0.1:{}/check'.format(sentinel.server_address[1]))
            pre = session.preflight(service_model(data))
            self.assertNotIn('url', pre.payload['proxy-groups'][1])
            self.assertEqual(pre.groups['Auto']['type'], 'Selector')
            session.discard()
            self.assertFalse(sentinel.hits)
            self.assertEqual([r['proxy'] for r in api.rules()], ['REJECT'])


if __name__ == '__main__':
    unittest.main()
