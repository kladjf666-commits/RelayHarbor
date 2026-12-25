"""T05 standalone beta session tests: local-only session logic and real core."""
import copy
import ctypes
import io
import json
import os
from pathlib import Path
import re
import socketserver
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared')]
import config_model
import core_api
import core_host
import standalone
import subscriptions
import test_core_api as t03
import test_core_host as t02

CANDIDATE = t02.CANDIDATE
CANDIDATE_SHA256 = t02.CANDIDATE_SHA256
CANDIDATE_VERSION = t02.CANDIDATE_VERSION
record = t02.record
plain = standalone._plain_protect

VALID_YAML = '''proxies:
- {name: A, type: http, server: 127.0.0.1, port: 39002}
- {name: B, type: http, server: 127.0.0.1, port: 39003}
- {name: C, type: http, server: 127.0.0.1, port: 39004}
proxy-groups:
- name: 手动组
  type: select
  proxies: [A, B, C, DIRECT]
- name: 自动组
  type: url-test
  url: http://127.0.0.1:39005/delay
  interval: 3600
  lazy: true
  proxies: [A, B]
rules:
- MATCH,手动组
'''


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class FakeBinary:
    def __init__(self, version):
        self.version = version
        self.sha256 = 'f' * 64


class FakeHost:
    def __init__(self, core, expected_version, port):
        self.core = core
        self.expected_version = expected_version
        self.requested_port = port
        self.port = port
        self.running = False
        self.exit_code = None
        self.pid = None
        self.control_port = None
        self.control_secret = ''
        self.instance_id = None
        self.stop_calls = 0
        self.binary = FakeBinary(expected_version)

    def start(self):
        if self.requested_port in self.core.occupied:
            raise core_host.PortInUse('内核无法绑定本机端口。', port=self.requested_port)
        if self.core.fail_start is not None:
            raise self.core.fail_start
        if self.requested_port:
            self.port = self.requested_port
        else:
            self.port = self.core.allocate_port()
        self.pid = self.core.next_pid()
        self.control_port = self.core.allocate_port()
        self.control_secret = 'fixture-secret'
        self.instance_id = 'fixture-{}'.format(self.pid)
        self.running = True
        self.exit_code = None
        self.core.started += 1
        return self

    def stop(self):
        self.stop_calls += 1
        if self.running:
            self.running = False
            self.exit_code = 0

    def poll(self):
        if self.running:
            return None
        return self.exit_code

    def crash(self, code=9):
        self.running = False
        self.exit_code = code

    def describe(self):
        return {'pid': self.pid, 'port': self.port, 'running': self.running,
                'version': self.expected_version}


class FakeAPI:
    def __init__(self, host, core):
        self.host = host
        self.core = core
        self._cancel = threading.Event()
        self.payload = {
            'mode': 'rule', 'mixed-port': host.port, 'bind-address': '127.0.0.1',
            'allow-lan': False, 'tun': {'enable': False}, 'rules': ['MATCH,REJECT'],
            'proxies': [], 'proxy-groups': [],
        }
        self._group_state = {}
        self.rules_list = self._compile_rules(self.payload['rules'])

    def _compile_rules(self, rules):
        simple = {
            'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD', 'DOMAIN-REGEX', 'IP-CIDR',
            'IP-CIDR6', 'SRC-IP-CIDR', 'DST-PORT', 'SRC-PORT', 'PROCESS-PATH',
            'PROCESS-NAME', 'PROCESS-PATH-REGEX', 'PROCESS-NAME-REGEX', 'GEOIP',
            'GEOSITE', 'NETWORK',
        }
        out = []
        for rule in rules:
            meta = config_model.rule_metadata(rule)
            kind = meta['kind']
            if kind in ('MATCH', 'FINAL'):
                mapped, payload = 'match', ''
            elif kind == 'SUB-RULE':
                mapped = 'subrules'
                payload = ','.join(meta['fields'][1:meta['index']]).strip()
            else:
                mapped = kind.replace('-', '').replace('_', '').lower()
                payload = (','.join(meta['fields'][1:meta['index']]).strip()
                           if kind in simple else '')
            out.append({'type': mapped, 'payload': payload, 'proxy': meta['target']})
        return out

    def _build_groups(self, payload, previous):
        providers = {}
        for name, item in (payload.get('proxy-providers') or {}).items():
            if isinstance(item, dict) and isinstance(item.get('payload'), list):
                providers[name] = [x.get('name') for x in item['payload']
                                   if isinstance(x, dict) and isinstance(x.get('name'), str)]
        proxy_names = [p['name'] for p in payload.get('proxies', [])
                       if isinstance(p, dict) and isinstance(p.get('name'), str)]
        proxy_types = {p['name']: p.get('type', '') for p in payload.get('proxies', [])
                       if isinstance(p, dict) and isinstance(p.get('name'), str)}
        type_map = {'select': 'Selector', 'url-test': 'URLTest', 'fallback': 'Fallback',
                    'load-balance': 'LoadBalance', 'relay': 'Relay'}
        groups = {}
        for group in payload.get('proxy-groups', []):
            name = group['name']
            members = []
            for item in group.get('proxies', []):
                if item not in members:
                    members.append(item)
            for provider in group.get('use', []):
                for item in providers.get(provider, []):
                    if item not in members:
                        members.append(item)
            if group.get('include-all') or group.get('include-all-proxies'):
                for item in proxy_names:
                    if item not in members:
                        members.append(item)
            if group.get('include-all') or group.get('include-all-providers'):
                for provider in providers:
                    for item in providers[provider]:
                        if item not in members:
                            members.append(item)
            if group.get('filter'):
                members = [m for m in members if re.search(group['filter'], m)]
            if group.get('exclude-filter'):
                members = [m for m in members if not re.search(group['exclude-filter'], m)]
            if group.get('exclude-type'):
                excluded = set(str(group['exclude-type']).split('|'))
                members = [m for m in members if proxy_types.get(m, '') not in excluded]
            now = previous.get(name)
            if now not in members:
                now = members[0] if members else None
            groups[name] = {'name': name,
                            'type': type_map.get(group.get('type'), 'Selector'),
                            'all': members, 'now': now}
        return groups

    def configs(self):
        result = copy.deepcopy(self.payload)
        result.setdefault('tun', {'enable': False})
        return result

    def rules(self):
        return copy.deepcopy(self.rules_list)

    def groups(self):
        return {k: copy.deepcopy(v) for k, v in self._group_state.items()}

    def proxies(self):
        result = {k: copy.deepcopy(v) for k, v in self._group_state.items()}
        for item in self.payload.get('proxies', []):
            result[item['name']] = {'name': item['name'], 'type': item.get('type', '')}
        return result

    def load_config(self, payload, force=False):
        if not isinstance(payload, dict):
            raise ValueError('fixture expects a dict payload')
        self.core.load_calls += 1
        if self.core.fail_load_at == self.core.load_calls:
            raise core_api.ControllerResponseError('injected load failure', status=500)
        previous = {k: v.get('now') for k, v in self._group_state.items()}
        self.payload = copy.deepcopy(payload)
        self._group_state = self._build_groups(self.payload, previous)
        self.rules_list = self._compile_rules(self.payload.get('rules', []))

    def select(self, group, node):
        if self.core.fail_select_once:
            self.core.fail_select_once = False
            raise core_api.ControllerResponseError('injected select failure', status=500)
        if group not in self._group_state:
            raise core_api.ControllerResponseError('missing group', status=404)
        if self._group_state[group]['type'] != 'Selector':
            raise core_api.ControllerResponseError('group is not selectable', status=400)
        if node not in self._group_state[group]['all']:
            raise core_api.ControllerResponseError('node not in group', status=400)
        self._group_state[group]['now'] = node
        self.core.select_calls.append((group, node))

    def cancel(self):
        self._cancel.set()

    def delay(self, node, url, timeout_ms=5000):
        behavior = self.core.delay_behavior.get(node, ('ms', 5))
        with self.core.delay_lock:
            self.core.delay_active += 1
            self.core.max_delay_active = max(self.core.max_delay_active,
                                             self.core.delay_active)
        try:
            if behavior == 'timeout':
                raise core_api.ControllerTimeout('节点延迟测试超时。', status=504)
            if behavior == 'error':
                raise core_api.ControllerResponseError('控制接口返回错误。', status=500)
            if behavior == 'hang':
                if self._cancel.wait(timeout_ms / 1000.0):
                    raise core_api.ControllerCancelled('控制接口请求已取消。')
                raise core_api.ControllerTimeout('节点延迟测试超时。', status=504)
            ms = int(behavior[1])
            if self._cancel.wait(ms / 1000.0):
                raise core_api.ControllerCancelled('控制接口请求已取消。')
            self.core.delay_values.append((node, url, timeout_ms))
            return ms
        finally:
            with self.core.delay_lock:
                self.core.delay_active -= 1


class FakeCore:
    def __init__(self, occupied=()):
        self.occupied = set(occupied)
        self.started = 0
        self.load_calls = 0
        self.select_calls = []
        self.fail_select_once = False
        self.fail_load_at = None
        self.fail_start = None
        self.delay_behavior = {}
        self.delay_values = []
        self.delay_active = 0
        self.max_delay_active = 0
        self.delay_lock = threading.Lock()
        self._pid = 41000
        self._port = 21000
        self.instances = []
        self.hosts = []

    def next_pid(self):
        self._pid += 1
        return self._pid

    def allocate_port(self):
        while self._port in self.occupied or any(
                getattr(h, 'control_port', None) == self._port for h in self.hosts):
            self._port += 1
        self._port += 1
        return self._port - 1

    def host_factory(self, core_path, sha, version, *, work_root, port=0,
                     startup_timeout=0, stop_timeout=0):
        host = FakeHost(self, version, port)
        self.hosts.append(host)
        return host

    def api_factory(self, host):
        api = FakeAPI(host, self)
        self.instances.append(api)
        return api


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.yaml = self.dir / 'local.yaml'
        self.yaml.write_text(VALID_YAML, encoding='utf-8')
        self.core = FakeCore()
        self.data = self.dir / 'data'

    def session(self, core=None, **kwargs):
        core = core or self.core
        s = standalone.StandaloneSession(
            self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
            data_root=self.data, host_factory=core.host_factory,
            api_factory=core.api_factory, protector=plain, **kwargs)
        self.addCleanup(s.close)
        return s

    def connected(self, port=0, **kwargs):
        s = self.session(**kwargs)
        imported = s.import_local(self.yaml)
        self.assertEqual(imported['status'], 'imported', imported.get('error'))
        state = s.connect(port)
        self.assertTrue(state['connected'], state.get('error'))
        return s, state

    def test_import_is_local_read_only_and_previews_groups(self):
        before = self.yaml.read_bytes()
        s = self.session()
        self.assertEqual(s.read()['status'], 'idle')
        state = s.import_local(str(self.yaml))
        self.assertEqual(state['status'], 'imported')
        self.assertEqual(state['error'], '')
        self.assertEqual(state['source']['name'], 'local.yaml')
        self.assertEqual(state['source']['sha256'], t02.sha256(self.yaml))
        self.assertEqual(state['address'], '')
        names = [g['name'] for g in state['groups']]
        self.assertEqual(names, ['手动组', '自动组'])
        manual = state['groups'][0]
        auto = state['groups'][1]
        self.assertFalse(manual['readOnly'])
        self.assertEqual(manual['members'], ['A', 'B', 'C', 'DIRECT'])
        self.assertEqual(manual['now'], '')
        self.assertTrue(auto['readOnly'])
        self.assertEqual(auto['type'], 'url-test')
        self.assertEqual(auto['members'], ['A', 'B'])
        self.assertEqual(self.core.started, 0)
        self.assertEqual(self.yaml.read_bytes(), before)
        record('T05-impl-import.json', {'groups': names, 'core_started': self.core.started,
                                        'source_unchanged': True})

    def test_bad_yaml_keeps_existing_import_and_reports_error(self):
        s = self.session()
        bad = self.dir / 'bad.yaml'
        bad.write_text('proxies: [unterminated\n  - {name: A}\n', encoding='utf-8')
        state = s.import_local(str(bad))
        self.assertEqual(state['status'], 'error')
        self.assertNotEqual(state['error'], '')
        self.assertEqual(state['groups'], [])
        good = s.import_local(str(self.yaml))
        self.assertEqual(good['status'], 'imported')
        self.assertEqual(good['error'], '')
        secret_bad = self.dir / 'secret.yaml'
        secret_bad.write_text('proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 1, password: SUPERSECRET}\n  bad: 1\n', encoding='utf-8')
        state = s.import_local(str(secret_bad))
        self.assertNotEqual(state['error'], '')
        self.assertNotIn('SUPERSECRET', state['error'])
        self.assertEqual(state['status'], 'imported')
        self.assertEqual(state['source']['name'], 'local.yaml')
        record('T05-C-bad-yaml.json', {'bad_error_present': True,
                                       'previous_source_kept': state['source']['name'],
                                       'secret_redacted': 'SUPERSECRET' not in state['error']})

    def test_remote_source_is_rejected_without_network(self):
        s = self.session()
        sentinel = t03.counter()
        self.addCleanup(t03.close_server, sentinel)
        url = 'http://127.0.0.1:{}/sub.yaml'.format(sentinel.server_address[1])
        state = s.import_local(url)
        self.assertEqual(state['status'], 'error')
        self.assertIn('远程', state['error'])
        time.sleep(0.1)
        self.assertEqual(sentinel.hits, [])
        record('T05-C-remote-source.json', {'sentinel_connections': len(sentinel.hits)})

    def test_connect_requires_import_and_uses_only_manual_selections(self):
        s = self.session()
        state = s.connect()
        self.assertFalse(state['connected'])
        self.assertIn('导入', state['error'])
        state = s.import_local(str(self.yaml))
        state = s.connect()
        self.assertTrue(state['connected'], state['error'])
        self.assertEqual(state['address'], '127.0.0.1:{}'.format(self.core.hosts[-1].port))
        self.assertEqual(state['port'], self.core.hosts[-1].port)
        self.assertEqual(state['coreVersion'], 'v1.19.35')
        self.assertEqual(self.core.started, 1)
        # Fresh memory: no recorded selection; core default is kept and no
        # automatic group is ever sent to selection.
        self.assertEqual(self.core.select_calls, [])
        groups = {g['name']: g for g in state['groups']}
        self.assertEqual(groups['手动组']['now'], 'A')
        self.assertEqual(groups['自动组']['now'], 'A')
        self.assertTrue(groups['自动组']['readOnly'])
        self.assertEqual(groups['自动组']['type'], 'url-test')
        self.assertFalse(groups['手动组']['readOnly'])
        record('T05-impl-connect.json', {'address': state['address'],
                                         'manual_now': groups['手动组']['now'],
                                         'auto_now': groups['自动组']['now'],
                                         'auto_readonly': groups['自动组']['readOnly'],
                                         'select_calls': self.core.select_calls})

    def test_select_switches_and_auto_group_is_read_only(self):
        s, state = self.connected()
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        groups = {g['name']: g for g in state['groups']}
        self.assertEqual(groups['手动组']['now'], 'B')
        self.assertIn(('手动组', 'B'), self.core.select_calls)
        before = list(self.core.select_calls)
        state = s.select('自动组', 'B')
        self.assertIn('只读', state['error'])
        self.assertEqual(self.core.select_calls, before)
        groups = {g['name']: g for g in state['groups']}
        self.assertEqual(groups['自动组']['now'], 'A')
        self.assertEqual(groups['手动组']['now'], 'B')
        state = s.select('手动组', '不存在')
        self.assertNotEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        record('T05-B-auto-readonly.json', {'auto_error': '只读',
                                            'auto_now_after': groups['自动组']['now'],
                                            'manual_now_after': groups['手动组']['now']})

    def test_refresh_follows_automatic_group_and_fails_closed_on_lost_readback(self):
        s, _ = self.connected()
        s.api._group_state['自动组']['now'] = 'B'
        state = s.read()
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['自动组'], 'B')
        self.assertTrue(state['connected'])
        s._next_readback = 0
        del s.api._group_state['手动组']
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['address'], '')
        self.assertIn('无法确认', state['error'])

    def test_core_crash_while_selecting_never_reports_connected(self):
        s, _ = self.connected()
        def crash(group, node):
            s.host.crash(9)
            raise core_api.ControllerUnavailable()
        s.api.select = crash
        state = s.select('手动组', 'B')
        self.assertFalse(state['connected'])
        self.assertIn('退出码 9', state['error'])

    def test_listener_disappears_before_windows_signals_process_exit(self):
        s, _ = self.connected()
        def wait(timeout):
            self.assertGreater(timeout, 0)
            s.host.crash(9)
            return 9
        def unavailable():
            raise core_api.ControllerUnavailable()
        s.host.wait = wait
        s.api.groups = unavailable
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertIn('退出码 9', state['error'])

    def test_failed_select_does_not_change_selection_or_memory(self):
        s, state = self.connected()
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        store = standalone.SelectionStore(self.data / 'selections.bin', plain).load()
        key = s.source_key
        self.assertEqual(store['sources'][key]['groups']['手动组'], 'B')
        self.core.fail_select_once = True
        state = s.select('手动组', 'A')
        self.assertNotEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        store2 = standalone.SelectionStore(self.data / 'selections.bin', plain).load()
        self.assertEqual(store2['sources'][key]['groups']['手动组'], 'B')
        record('T05-impl-failed-select.json', {'now_after_failure': 'B',
                                               'memory_after_failure': 'B'})

    def test_restart_restores_last_confirmed_manual_selection(self):
        s, state = self.connected()
        s.select('手动组', 'B')
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'imported')
        s.close()
        core2 = FakeCore()
        s2 = self.session(core=core2)
        state = s2.import_local(str(self.yaml))
        groups = {g['name']: g for g in state['groups']}
        self.assertEqual(groups['手动组']['now'], 'B')
        state = s2.connect()
        self.assertTrue(state['connected'], state.get('error'))
        groups = {g['name']: g for g in state['groups']}
        self.assertEqual(groups['手动组']['now'], 'B')
        self.assertIn(('手动组', 'B'), core2.select_calls)
        self.assertFalse(any(g == '自动组' for g, _ in core2.select_calls))
        self.assertEqual(state['error'], '')
        # Stop at B and restart once more: still B.
        s2.disconnect()
        s2.close()
        core3 = FakeCore()
        s3 = self.session(core=core3)
        s3.import_local(str(self.yaml))
        state = s3.connect()
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        record('T05-A-restart-memory.json', {'restored_selected': 'B',
                                             'restored_twice': True,
                                             'auto_select_calls': 0})

    def test_failed_connect_does_not_overwrite_old_memory(self):
        s, _ = self.connected()
        s.select('手动组', 'B')
        s.disconnect()
        s.close()
        core2 = FakeCore()
        core2.fail_load_at = 2
        s2 = self.session(core=core2)
        s2.import_local(str(self.yaml))
        state = s2.connect()
        self.assertFalse(state['connected'])
        self.assertNotEqual(state['error'], '')
        self.assertEqual(core2.hosts[-1].stop_calls, 1)
        store = standalone.SelectionStore(self.data / 'selections.bin', plain).load()
        key = s2.source_key
        self.assertEqual(store['sources'][key]['groups']['手动组'], 'B')
        record('T05-impl-failed-connect-memory.json', {'memory_kept': 'B',
                                                       'host_stopped': True})

    def test_invalid_filtered_memory_falls_back_without_blocking_connect(self):
        s, _ = self.connected()
        s.select('手动组', 'B')
        s.disconnect()
        s.close()
        changed = self.dir / 'filtered.yaml'
        changed.write_text('''proxies:
- {name: A, type: http, server: 127.0.0.1, port: 39002}
- {name: B, type: http, server: 127.0.0.1, port: 39003}
proxy-groups:
- name: 手动组
  type: select
  filter: "^A$"
  proxies: [A, B]
rules:
- MATCH,手动组
''', encoding='utf-8')
        # Same path key only if source path matches; rewrite the original file
        # keeps the same source identity while changing the group filter.
        self.yaml.write_text(changed.read_text(encoding='utf-8'), encoding='utf-8')
        core2 = FakeCore()
        s2 = self.session(core=core2)
        s2.import_local(str(self.yaml))
        state = s2.connect()
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        record('T05-impl-filtered-fallback.json', {'selected': 'A', 'connected': True})

    def test_port_conflict_reports_error_and_can_retry(self):
        port = free_port()
        core = FakeCore(occupied={port})
        s = self.session(core=core)
        s.import_local(str(self.yaml))
        state = s.connect(port)
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('占用', state['error'])
        self.assertEqual(state['address'], '')
        self.assertEqual(core.hosts[-1].stop_calls, 1)
        after = s.read()
        self.assertFalse(after['connected'])
        state = s.connect()
        self.assertTrue(state['connected'], state.get('error'))
        self.assertNotEqual(state['address'], '')
        record('T05-C-port-conflict.json', {'conflict_error': '占用',
                                            'retry_connected': True,
                                            'address': state['address']})

    def test_core_abnormal_exit_state_is_real_and_cleanup_runs(self):
        s, state = self.connected()
        s.select('手动组', 'B')
        host = s.host
        pid = state['pid']
        host.crash(9)
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('退出码 9', state['error'])
        self.assertEqual(state['address'], '')
        self.assertEqual(state['port'], 0)
        self.assertEqual(state['pid'], 0)
        self.assertEqual(s.host, None)
        self.assertGreaterEqual(host.stop_calls, 1)
        # repeated disconnect after crash is harmless
        state = s.disconnect()
        self.assertNotEqual(state['status'], 'error')
        self.assertTrue(state['status'] in ('imported', 'idle'))
        # memory still restores B after explicit reconnect
        state = s.connect()
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        record('T05-C-core-exit.json', {'exit_code': 9, 'connected_after': False,
                                        'cleanup_stop_calls': host.stop_calls,
                                        'reconnected_selected': 'B'})

    def test_disconnect_is_idempotent_and_stops_core(self):
        s, state = self.connected()
        host = self.core.hosts[-1]
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        self.assertEqual(state['status'], 'imported')
        self.assertEqual(host.stop_calls, 1)
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        self.assertEqual(host.stop_calls, 1)
        state = s.disconnect()
        self.assertEqual(state['error'], '')
        record('T05-C-repeated-disconnect.json', {'stop_calls': host.stop_calls,
                                                  'repeated_error': False})

    def test_fast_switching_ends_on_last_selection(self):
        s, state = self.connected()
        sequence = ['B', 'A', 'B', 'C', 'A', 'B']
        for node in sequence:
            state = s.select('手动组', node)
            self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertEqual(self.core.select_calls[-1], ('手动组', 'B'))
        store = standalone.SelectionStore(self.data / 'selections.bin', plain).load()
        self.assertEqual(store['sources'][s.source_key]['groups']['手动组'], 'B')
        record('T05-B-fast-switch.json', {'sequence': sequence, 'final': 'B'})

    def test_disconnected_delay_deny_and_cleanup(self):
        adapter = Mock()
        s = self.session(system_proxy_adapter=adapter)
        baseline = s.import_local(self.yaml)
        adapter.reset_mock()
        self.core.delay_behavior = {'A': ('ms', 12), 'B': 'timeout'}
        cmd = {'group': '自动组', 'url': 'http://127.0.0.1:9/delay'}
        state = s.delay_start(cmd)
        self.assertTrue(state['delayRun']['active'], state['error'])
        self.assertFalse(state['connected'])
        self.assertEqual((state['pid'], state['port'], state['address']), (0, 0, ''))
        self.assertIsNone(s.host)
        self.assertIsNone(s.api)
        probe = self.core.hosts[0]
        self.assertEqual(probe.requested_port, 0)
        loaded = self.core.instances[0].payload
        self.assertEqual(loaded['rules'], ['MATCH,REJECT'])
        self.assertFalse(loaded['allow-lan'] or loaded['tun']['enable'] or loaded['dns']['enable'])
        self.assertTrue(all(g['type'] == 'select' and 'url' not in g for g in loaded['proxy-groups']))
        for future in s._delay_futures:
            future.result(timeout=3)
        state = s.read()
        self.assertFalse(probe.running)
        self.assertEqual(probe.stop_calls, 1)
        self.assertIsNone(s._delay_host)
        self.assertEqual([d['state'] for d in state['delays']], ['ok', 'timeout'])
        self.assertFalse(state['delayRun']['active'])
        for key in ('activeId', 'status', 'systemProxy', 'mode', 'groups', 'traffic', 'usage'):
            self.assertEqual(state[key], baseline[key])
        self.assertTrue(all(call[0] == 'available_hint' for call in adapter.mock_calls))

    def test_disconnected_delay_cancel_restart_connect_and_close(self):
        s = self.session()
        s.import_local(self.yaml)
        self.core.delay_behavior = {'A': 'hang'}
        cmd = {'nodes': ['A'], 'url': 'http://127.0.0.1:9/delay'}
        for action in ('cancel', 'restart', 'switch', 'connect', 'close'):
            self.assertTrue(s.delay_start(cmd)['delayRun']['active'])
            host = s._delay_host
            if action == 'cancel':
                self.assertTrue(s.delay_cancel()['delayRun']['cancelled'])
            elif action == 'restart':
                self.assertTrue(s.delay_start(cmd)['delayRun']['active'])
                self.assertIsNot(s._delay_host, host)
            elif action == 'switch':
                other = self.dir/'other.yaml'
                other.write_text(VALID_YAML, encoding='utf-8')
                self.assertFalse(s.import_local(other)['error'])
            elif action == 'connect':
                self.assertTrue(s.connect(0)['connected'])
                self.assertIsNot(s.host, host)
                self.assertTrue(s.host.running)
                s.disconnect()
            else:
                s.close()
            self.assertFalse(host.running)
            self.assertEqual(host.stop_calls, 1)
        self.assertFalse(any(h.running for h in self.core.hosts))

    def test_disconnected_delay_invalid_start_load_worker_failure_and_crash(self):
        s = self.session()
        cmd = {'group': '手动组', 'url': 'http://127.0.0.1:9/delay'}
        self.assertTrue(s.delay_start(cmd)['error'])
        s.import_local(self.yaml)
        for bad in (dict(cmd, url='file:///invalid'), dict(cmd, nodes=['DIRECT']),
                    dict(cmd, group='missing'), dict(cmd, timeoutMs=0)):
            self.assertTrue(s.delay_start(bad)['error'])
        self.assertEqual(self.core.started, 0)
        self.core.fail_start = core_host.CoreLaunchError('test')
        self.assertTrue(s.delay_start(cmd)['error'])
        self.core.fail_start = None
        self.core.fail_load_at = 1
        self.assertTrue(s.delay_start(cmd)['error'])
        self.assertIsNone(s._delay_host)
        with patch.object(s._ensure_executor(), 'submit', side_effect=RuntimeError):
            self.assertTrue(s.delay_start(cmd)['error'])
        self.core.delay_behavior = {'A': 'hang'}
        self.assertTrue(s.delay_start(cmd)['delayRun']['active'])
        s._delay_host.crash()
        state = s.read()
        self.assertIn('意外退出', state['error'])
        self.assertTrue(state['delayRun']['cancelled'])
        self.assertFalse(state['connected'])
        self.assertFalse(any(h.running for h in self.core.hosts))
        self.assertIsNone(s._delay_host)

    def test_disconnected_delay_default_and_failure_types(self):
        s = self.session()
        s.import_local(self.yaml)
        self.core.delay_behavior = {'A': ('ms', 10), 'B': 'error', 'C': 'timeout'}
        s.delay_start({'group': '手动组', 'url': 'http://127.0.0.1:9/delay'})
        for future in s._delay_futures:
            future.result(timeout=5)
        delays = {d['node']: d for d in s.read()['delays']}
        self.assertEqual(self.core.delay_values[-1][2], 10000)
        self.assertEqual(delays['B']['state'], 'error')
        self.assertEqual(delays['B']['text'], '内核返回 500')
        self.assertEqual(delays['C']['text'], '超时')
        self.assertIsNone(s._delay_host)

    def test_delay_concurrency_limit_and_timeout_text(self):
        s, state = self.connected(delay_workers=4)
        self.core.delay_behavior = {
            'A': ('ms', 80), 'B': ('ms', 80), 'C': 'timeout',
            'D': ('ms', 80), 'E': ('ms', 80), 'F': ('ms', 80),
        }
        # extra nodes are not in the model but delay accepts an explicit list
        state = s.delay_start({'nodes': ['A', 'B', 'C', 'D', 'E', 'F'],
                               'url': 'http://127.0.0.1:9/delay', 'timeoutMs': 1000})
        self.assertEqual(state['error'], '')
        self.assertTrue(state['delayRun']['active'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = s.read()
            if not state['delayRun']['active']:
                break
            time.sleep(0.02)
        self.assertFalse(state['delayRun']['active'])
        self.assertEqual(state['delayRun']['done'], 6)
        delays = {d['node']: d for d in state['delays']}
        self.assertEqual(delays['C']['state'], 'timeout')
        self.assertEqual(delays['C']['text'], '超时')
        for node in ('A', 'B', 'D', 'E', 'F'):
            self.assertEqual(delays[node]['state'], 'ok')
            self.assertTrue(delays[node]['text'].endswith(' ms'))
        self.assertLessEqual(self.core.max_delay_active, 4)
        self.assertGreaterEqual(self.core.max_delay_active, 2)
        record('T05-B-delay.json', {'max_concurrency': self.core.max_delay_active,
                                    'timeout_text': delays['C']['text'],
                                    'results': {k: v['text'] for k, v in delays.items()}})

    def test_delay_cancel_is_fast_and_result_is_cancelled(self):
        s, _ = self.connected(delay_workers=4)
        self.core.delay_behavior = {'A': 'hang', 'B': 'hang'}
        state = s.delay_start({'nodes': ['A', 'B'],
                               'url': 'http://127.0.0.1:9/delay', 'timeoutMs': 8000})
        self.assertTrue(state['delayRun']['active'])
        time.sleep(0.1)
        started = time.monotonic()
        state = s.delay_cancel()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0)
        self.assertFalse(state['delayRun']['active'])
        self.assertTrue(state['delayRun']['cancelled'])
        delays = {d['node']: d for d in state['delays']}
        for node in ('A', 'B'):
            self.assertEqual(delays[node]['state'], 'cancelled')
            self.assertEqual(delays[node]['text'], '已取消')
        # Session stays usable after cancel.
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        record('T05-B-delay-cancel.json', {'cancel_return_ms': int(elapsed * 1000),
                                           'cancelled': True,
                                           'usable_after_cancel': True})

    def test_stale_delay_result_does_not_override_new_selection(self):
        s, _ = self.connected(delay_workers=2)
        self.core.delay_behavior = {'A': ('ms', 400), 'B': ('ms', 400)}
        s.delay_start({'nodes': ['A', 'B'],
                       'url': 'http://127.0.0.1:9/delay', 'timeoutMs': 2000})
        time.sleep(0.05)
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        self.assertTrue(state['delayRun']['cancelled'])
        time.sleep(0.5)
        state = s.read()
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertTrue(all(d['state'] == 'cancelled' for d in state['delays']))
        record('T05-B-stale-delay.json', {'final': 'B', 'stale_discarded': True})

    def test_protocol_roundtrip_with_fake_core(self):
        s = self.session()
        commands = [
            {'action': 'read'},
            {'action': 'import', 'source': str(self.yaml)},
            {'action': 'connect', 'port': 0},
            {'action': 'select', 'group': '手动组', 'node': 'B'},
            {'action': 'delay', 'group': '手动组', 'url': 'http://127.0.0.1:9/delay',
             'timeoutMs': 500},
            {'action': 'disconnect'},
            {'action': 'unknown'},
        ]
        raw_in = ''.join(json.dumps(c) + '\n' for c in commands).encode('utf-8')
        out = io.BytesIO()
        standalone.run_protocol(s, io.BytesIO(raw_in), out)
        replies = [json.loads(line) for line in out.getvalue().decode('utf-8').splitlines()]
        self.assertEqual(len(replies), len(commands))
        self.assertEqual(replies[1]['status'], 'imported')
        self.assertTrue(replies[2]['connected'])
        self.assertEqual({g['name']: g['now'] for g in replies[3]['groups']}['手动组'], 'B')
        self.assertFalse(replies[5]['connected'])
        self.assertNotEqual(replies[6]['error'], '')
        self.assertIsNone(s.host)

    def test_bridge_cleanup_on_disconnect_stops_only_own_core(self):
        s, _ = self.connected()
        host = self.core.hosts[-1]
        s.close()
        self.assertEqual(host.stop_calls, 1)
        self.assertFalse(host.running)
        self.assertIsNone(s.host)




class _Loopback(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class TargetHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
        except OSError:
            return
        head = data.split(b'\r\n\r\n', 1)[0].decode('latin1')
        lines = head.split('\r\n')
        parts = lines[0].split(' ')
        path = parts[1] if len(parts) > 1 else ''
        via = ''
        for line in lines[1:]:
            if line.lower().startswith('x-via:'):
                via = line.split(':', 1)[1].strip()
        event = {'path': path, 'via': via}
        with self.server.lock:
            self.server.records.append(event)
        if path.startswith('/delay'):
            response = b'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
        else:
            body = ('via=' + via).encode('ascii')
            response = (b'HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: '
                        + str(len(body)).encode('ascii')
                        + b'\r\nConnection: close\r\n\r\n' + body)
        try:
            self.request.sendall(response)
        except OSError:
            pass


class ForwardHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
        except OSError:
            return
        head = data.split(b'\r\n\r\n', 1)[0].decode('latin1')
        lines = head.split('\r\n')
        parts = lines[0].split(' ')
        if len(parts) < 2:
            return
        method, uri = parts[0], parts[1]
        address = '127.0.0.1:{}'.format(self.server.target_port)
        if method == 'CONNECT':
            if uri != address:
                return
            self.request.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            with self.request.makefile('rb') as incoming:
                parts = incoming.readline(8192).decode('latin1').split()
                if len(parts) != 3:
                    return
                method, uri = parts[:2]
                while incoming.readline(8192) not in (b'', b'\r\n'):
                    pass
        if method not in ('GET', 'HEAD'):
            return
        if uri.startswith('http://'):
            parsed = urlsplit(uri)
            if parsed.netloc != address:
                return
            host = parsed.hostname or '127.0.0.1'
            port = parsed.port or 80
            path = parsed.path or '/'
            if parsed.query:
                path += '?' + parsed.query
            host_header = '{}:{}'.format(host, port)
        else:
            host, port, path, host_header = '127.0.0.1', self.server.target_port, uri, address
        with self.server.lock:
            self.server.requests.append({'method': method, 'uri': uri, 'via': self.server.marker})
        try:
            upstream = socket.create_connection((host, port), timeout=4)
        except OSError:
            try:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
            except OSError:
                pass
            return
        try:
            with upstream:
                upstream.settimeout(5)
                request = ('{} {} HTTP/1.1\r\nHost: {}\r\nX-Via: {}\r\nConnection: close\r\n\r\n'
                           .format(method, path, host_header, self.server.marker)).encode('ascii')
                upstream.sendall(request)
                response = b''
                while True:
                    chunk = upstream.recv(4096)
                    if not chunk:
                        break
                    response += chunk
            self.request.sendall(response)
        except OSError:
            pass


class HangingHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(30)
            self.request.recv(4096)
        except OSError:
            pass
        self.server.release.wait(20)


class StaticServer(_Loopback):
    def __init__(self, handler, marker=None, target_port=None):
        self.records = []
        self.requests = []
        self.lock = threading.Lock()
        self.marker = marker
        self.target_port = target_port
        self.release = threading.Event()
        super().__init__(('127.0.0.1', 0), handler)

    def close(self):
        self.release.set()
        t03.close_server(self)


def start_server(server):
    return t03.serve(server)


def raw_proxy_get(proxy_port, target_port, path='/probe', timeout=6.0):
    request = ('GET http://127.0.0.1:{}{} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\n'
               'Proxy-Connection: close\r\nConnection: close\r\n\r\n').format(
                   target_port, path, target_port)
    with socket.create_connection(('127.0.0.1', proxy_port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request.encode('ascii'))
        data = b''
        while True:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
    head, _, body = data.partition(b'\r\n\r\n')
    head_text = head.decode('latin1', 'replace')
    if 'transfer-encoding: chunked' in head_text.lower():
        decoded = b''
        rest = body
        try:
            while True:
                size_line, rest = rest.split(b'\r\n', 1)
                size = int(size_line.split(b';')[0].strip(), 16)
                if size == 0:
                    break
                decoded += rest[:size]
                rest = rest[size + 2:]
        except Exception:
            decoded = body
        body = decoded
    return head_text, body.decode('utf-8', 'replace')


class RealCoreFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / 'data'

    def servers(self):
        target = StaticServer(TargetHandler)
        front_a = StaticServer(ForwardHandler, marker='A', target_port=target.server_address[1])
        front_b = StaticServer(ForwardHandler, marker='B', target_port=target.server_address[1])
        hanging = StaticServer(HangingHandler)
        closed_port = free_port()
        for server in (target, front_a, front_b, hanging):
            start_server(server)
            self.addCleanup(server.close)
        return {
            'target': target, 'a': front_a, 'b': front_b, 'hanging': hanging,
            'target_port': target.server_address[1],
            'a_port': front_a.server_address[1],
            'b_port': front_b.server_address[1],
            'hanging_port': hanging.server_address[1],
            'closed_port': closed_port,
        }

    def yaml_file(self, ports):
        lines = [
            'proxies:',
            '- {name: A, type: http, server: 127.0.0.1, port: %d}' % ports['a_port'],
            '- {name: B, type: http, server: 127.0.0.1, port: %d}' % ports['b_port'],
            '- {name: C, type: http, server: 127.0.0.1, port: %d}' % ports['closed_port'],
            '- {name: H, type: http, server: 127.0.0.1, port: %d}' % ports['hanging_port'],
            'proxy-groups:',
            '- name: 手动组',
            '  type: select',
            '  proxies: [A, B, C, DIRECT]',
            '- name: 自动组',
            '  type: url-test',
            '  url: http://127.0.0.1:%d/delay' % ports['target_port'],
            '  interval: 3600',
            '  lazy: true',
            '  proxies: [A, B]',
            '- name: Slow',
            '  type: select',
            '  proxies: [H]',
            'rules:',
            '- MATCH,手动组',
            '',
        ]
        path = self.dir / 'package-local.yaml'
        path.write_text('\n'.join(lines), encoding='utf-8')
        return path

    def wait_delay(self, s, timeout=20):
        deadline = time.monotonic() + timeout
        state = s.read()
        while state['delayRun']['active'] and time.monotonic() < deadline:
            time.sleep(0.05)
            state = s.read()
        self.assertFalse(state['delayRun']['active'])
        return state


@unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(),
                     'real Mihomo core requires Windows and local candidate')
class RealCore(RealCoreFixture):
    def test_disconnected_resolves_subscription_proxy_host(self):
        ports = self.servers()
        s = self.make_session()
        path = self.yaml_file(ports)
        source = path.read_text(encoding='utf-8').replace(
            'server: 127.0.0.1', 'server: relay.test.invalid', 1)
        path.write_text(source + 'hosts:\n  relay.test.invalid: 127.0.0.1\n'
                        'dns:\n  enable: true\n  use-hosts: true\n'
                        '  nameserver: [127.0.0.1:1]\n', encoding='utf-8')
        base = s.import_local(path)
        self.assertFalse(base['error'], base['error'])
        state = s.delay_start({'nodes': ['A'], 'url':
            'http://127.0.0.1:{}/delay'.format(ports['target_port'])})
        self.assertTrue(state['delayRun']['active'], state['error'])
        for future in s._delay_futures:
            future.result(timeout=15)
        result = s.read()
        self.assertEqual(result['delays'][0]['state'], 'ok')
        self.assertEqual(result['systemProxy'], base['systemProxy'])
        self.assertFalse(result['connected'])
        self.assertIsNone(s._delay_host)

    def test_disconnected_delay_local_core_only(self):
        ports = self.servers()
        s = self.make_session()
        baseline = s.import_local(self.yaml_file(ports))
        url = 'http://127.0.0.1:{}/delay'.format(ports['target_port'])
        state = s.delay_start({'group': '手动组', 'url': url, 'timeoutMs': 1500})
        self.assertTrue(state['delayRun']['active'], state['error'])
        self.assertFalse(state['connected'])
        for future in s._delay_futures:
            future.result(timeout=10)
        state = s.read()
        self.assertEqual({r['node']: r['state'] for r in state['delays']},
                         {'A': 'ok', 'B': 'ok', 'C': 'error'})
        self.assertEqual(state['systemProxy'], baseline['systemProxy'])
        self.assertFalse(any(s.cores_root.iterdir()))
        state = s.delay_start({'group': 'Slow', 'url': url, 'timeoutMs': 8000})
        self.assertTrue(state['delayRun']['active'], state['error'])
        probe = s._delay_host
        port, control = probe.port, probe.control_port
        self.assertTrue(probe.running)
        self.assertEqual(core_api.CoreAPI(probe).rules()[0]['proxy'], 'REJECT')
        self.assertTrue(s.delay_cancel()['delayRun']['cancelled'])
        self.assertFalse(probe.running)
        self.assertFalse(any(s.cores_root.iterdir()))
        for listener in (port, control):
            self.assertFalse(core_host._loopback_listener_pid(listener))
        self.assertFalse(s.connected)

    def make_session(self):
        s = standalone.StandaloneSession(
            CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION, data_root=self.data)
        self.addCleanup(s.close)
        return s

    def test_t05_a_path_records_readback_and_restart_memory(self):
        ports = self.servers()
        yaml = self.yaml_file(ports)
        s = self.make_session()
        state = s.import_local(str(yaml))
        self.assertEqual(state['status'], 'imported', state.get('error'))
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        steps = []

        def request_and_check(via, ident):
            before = len(ports['target'].records)
            head, body = raw_proxy_get(port, ports['target_port'], '/probe?id=' + ident)
            self.assertIn('200', head.split('\r\n')[0])
            self.assertEqual(body, 'via=' + via)
            new = ports['target'].records[before:]
            self.assertTrue(any(r['path'] == '/probe?id=' + ident and r['via'] == via
                                for r in new), new)
            front = ports['a'] if via == 'A' else ports['b']
            self.assertTrue(any('/probe?id=' + ident in r['uri'] for r in front.requests))

        state = s.read()
        now = {g['name']: g['now'] for g in state['groups']}['手动组']
        self.assertEqual(now, 'A')
        request_and_check('A', '1')
        steps.append({'step': 'A', 'readback': now, 'via': 'A', 'id': 1})
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        now = {g['name']: g['now'] for g in state['groups']}['手动组']
        self.assertEqual(now, 'B')
        request_and_check('B', '2')
        steps.append({'step': 'B', 'readback': now, 'via': 'B', 'id': 2})
        auto_before = {g['name']: g['now'] for g in state['groups']}['自动组']
        state = s.select('自动组', 'B')
        self.assertIn('只读', state['error'])
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['自动组'], auto_before)
        state = s.select('手动组', 'A')
        self.assertEqual(state['error'], '')
        now = {g['name']: g['now'] for g in state['groups']}['手动组']
        self.assertEqual(now, 'A')
        request_and_check('A', '3')
        steps.append({'step': 'A', 'readback': now, 'via': 'A', 'id': 3})
        # Stop at B and restart: selection memory restores B.
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        state = s.disconnect()
        s.close()
        s2 = self.make_session()
        s2.import_local(str(yaml))
        state = s2.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        now = {g['name']: g['now'] for g in state['groups']}['手动组']
        self.assertEqual(now, 'B')
        request_and_check('B', '4')
        record('T05-A-real.json', {
            'steps': steps, 'target_connections': len(ports['target'].records),
            'front_a_requests': len(ports['a'].requests),
            'front_b_requests': len(ports['b'].requests),
            'restart_selected': now, 'restart_request_via': 'B',
            'mode': state.get('status'), 'address': state['address']})
        state = s2.disconnect()
        s2.close()

    def test_t05_b_timeout_cancel_rapid_and_auto_readonly(self):
        ports = self.servers()
        yaml = self.yaml_file(ports)
        s = self.make_session()
        s.import_local(str(yaml))
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        url = 'http://127.0.0.1:{}/delay'.format(ports['target_port'])
        state = s.delay_start({'nodes': ['A', 'B', 'C'], 'url': url, 'timeoutMs': 1500})
        self.assertEqual(state['error'], '')
        state = self.wait_delay(s, 20)
        delays = {d['node']: d for d in state['delays']}
        self.assertEqual(delays['A']['state'], 'ok')
        self.assertEqual(delays['B']['state'], 'ok')
        self.assertEqual(delays['C']['state'], 'error')
        self.assertEqual(delays['C']['text'], '内核返回 503')
        # Cancel with a hanging upstream must return promptly.
        state = s.delay_start({'nodes': ['H'], 'url': url, 'timeoutMs': 8000})
        self.assertTrue(state['delayRun']['active'])
        time.sleep(0.2)
        started = time.monotonic()
        state = s.delay_cancel()
        cancel_ms = int((time.monotonic() - started) * 1000)
        self.assertLess(cancel_ms, 1500)
        self.assertTrue(state['delayRun']['cancelled'])
        self.assertEqual({d['node']: d['state'] for d in state['delays']}['H'], 'cancelled')
        # Rapid switch: final request path and readback match the last choice.
        sequence = ['B', 'A', 'C', 'B', 'A', 'B']
        for node in sequence:
            state = s.select('手动组', node)
            self.assertEqual(state['error'], '')
        now = {g['name']: g['now'] for g in state['groups']}['手动组']
        self.assertEqual(now, 'B')
        head, body = raw_proxy_get(port, ports['target_port'], '/probe?id=rapid')
        self.assertEqual(body, 'via=B')
        self.assertTrue(any('/probe?id=rapid' in r['uri'] for r in ports['b'].requests))
        record('T05-B-real.json', {
            'delay': {k: {'state': v['state'], 'text': v['text']} for k, v in delays.items()},
            'cancel_return_ms': cancel_ms, 'cancel_used_hanging_proxy': True,
            'rapid_sequence': sequence, 'rapid_final': now, 'rapid_via': 'B',
            'auto_readonly_error': '只读'})
        s.disconnect()
        s.close()

    def test_t05_c_port_conflict_core_exit_and_no_residue(self):
        ports = self.servers()
        yaml = self.yaml_file(ports)
        # Port conflict on a real loopback listener.
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(('127.0.0.1', 0))
        blocker.listen(1)
        busy = blocker.getsockname()[1]
        self.addCleanup(blocker.close)
        s = self.make_session()
        s.import_local(str(yaml))
        state = s.connect(busy)
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('占用', state['error'])
        self.assertEqual(state['address'], '')
        blocker.close()
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        pid = state['pid']
        # Abnormal core exit: kill only our own core process.
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel32.TerminateProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x0001, False, int(pid))
        self.assertTrue(handle)
        try:
            kernel32.TerminateProcess(handle, 9)
        finally:
            kernel32.CloseHandle(handle)
        host = s.host
        deadline = time.monotonic() + 5
        state = s.read()
        while state['connected'] and time.monotonic() < deadline:
            time.sleep(0.05)
            state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('退出码', state['error'])
        self.assertEqual(state['address'], '')
        self.assertTrue(t02.wait_not_listening(port, timeout=5))
        self.assertTrue(t02.wait_gone(pid, timeout=5))
        directory = host.directory
        if directory:
            self.assertFalse(Path(directory).exists())
        state = s.disconnect()
        self.assertEqual(state['error'], '')
        state = s.disconnect()
        self.assertEqual(state['error'], '')
        # Normal connect then repeated disconnect: no listening port or process.
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        pid = state['pid']
        host = s.host
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        state = s.disconnect()
        self.assertEqual(state['error'], '')
        self.assertTrue(t02.wait_not_listening(port, timeout=5))
        self.assertTrue(t02.wait_gone(pid, timeout=5))
        if host.directory:
            self.assertFalse(Path(host.directory).exists())
        s.close()
        record('T05-C-real.json', {
            'port_conflict_error': '占用', 'conflict_recovered': True,
            'core_exit_detected': True, 'exit_code_text': '退出码',
            'port_not_listening': True, 'pid_gone': True,
            'repeated_disconnect_clean': True, 'temp_directory_removed': True})


PACKAGE = Path(os.environ.get(
    'RH_STANDALONE_PACKAGE', str(ROOT / 'build' / 'RelayHarbor-1.2.1')))


@unittest.skipUnless(os.name == 'nt' and (PACKAGE / 'standalone.py').is_file()
                     and (PACKAGE / 'mihomo' / 'mihomo-windows-amd64-v1.exe').is_file(),
                     'packaged client is not present')
class PackagedEntry(RealCoreFixture):
    def test_packaged_entry_a_b_a_and_disconnect(self):
        ports = self.servers()
        yaml = self.yaml_file(ports)
        env = os.environ.copy()
        env['RH_STANDALONE_DATA'] = str(self.data / 'packaged-data')
        proc = subprocess.Popen(
            [sys.executable, '-I', '-B', '-S', '-X', 'utf8',
             str(PACKAGE / 'standalone.py')],
            cwd=str(PACKAGE), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(lambda: (proc.stdin.close(), proc.wait(timeout=10))
                        if proc.poll() is None else None)

        def send(cmd):
            proc.stdin.write((json.dumps(cmd) + '\n').encode('utf-8'))
            proc.stdin.flush()
            line = proc.stdout.readline()
            self.assertTrue(line, 'packaged entry closed the channel')
            return json.loads(line.decode('utf-8'))

        state = send({'action': 'read'})
        self.assertEqual(state['status'], 'idle')
        state = send({'action': 'import', 'source': str(yaml)})
        self.assertEqual(state['status'], 'imported', state.get('error'))
        state = send({'action': 'connect', 'port': 0})
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(state['coreVersion'], 'v1.19.35')
        expected = '1.2.1'
        if (PACKAGE / 'package.json').exists():
            manifest = json.loads((PACKAGE / 'package.json').read_text(encoding='utf-8-sig'))
            self.assertEqual(manifest['version'], expected)
        self.assertEqual(state['betaVersion'], expected)
        port = state['port']
        steps = []

        def check(via, ident):
            before = len(ports['target'].records)
            head, body = raw_proxy_get(port, ports['target_port'], '/probe?id=' + ident)
            self.assertEqual(body, 'via=' + via)
            new = ports['target'].records[before:]
            self.assertTrue(any(r['path'] == '/probe?id=' + ident and r['via'] == via
                                for r in new))
            return {'via': via, 'id': ident, 'body': body}

        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        steps.append(dict(check('A', 'p1'), readback='A'))
        state = send({'action': 'select', 'group': '手动组', 'node': 'B'})
        self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        steps.append(dict(check('B', 'p2'), readback='B'))
        state = send({'action': 'select', 'group': '手动组', 'node': 'A'})
        self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        steps.append(dict(check('A', 'p3'), readback='A'))
        state = send({'action': 'delay', 'nodes': ['C'], 'timeoutMs': 1500,
                      'url': 'http://127.0.0.1:{}/delay'.format(ports['target_port'])})
        self.assertEqual(state['error'], '')
        deadline = time.monotonic() + 15
        while state['delayRun']['active'] and time.monotonic() < deadline:
            time.sleep(0.05)
            state = send({'action': 'read'})
        delays = {d['node']: d for d in state['delays']}
        self.assertEqual(delays['C']['text'], '内核返回 503')
        state = send({'action': 'disconnect'})
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        record('T05-A-packaged.json', {
            'package': PACKAGE.name, 'steps': steps,
            'target_records': [r for r in ports['target'].records
                               if r['path'].startswith('/probe')],
            'front_a_requests': [r['uri'] for r in ports['a'].requests],
            'front_b_requests': [r['uri'] for r in ports['b'].requests],
            'timeout_text': delays['C']['text'], 'disconnected': True})
        proc.stdin.close()
        code = proc.wait(timeout=15)
        self.assertEqual(code, 0)


if __name__ == '__main__':
    unittest.main()
