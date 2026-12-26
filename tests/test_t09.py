"""T09 residential chain, application policy and encrypted credential tests."""
import copy
import ipaddress
import json
import os
from pathlib import Path
import re
import socketserver
import shutil
import subprocess
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
import config_model
import residential_policy as rp
import routing
import standalone
import test_core_host as t02
import test_standalone as t05
import test_t06 as t06

record = t05.record
cipher = t06.cipher
CANDIDATE = t05.CANDIDATE
CANDIDATE_SHA256 = t05.CANDIDATE_SHA256
CANDIDATE_VERSION = t05.CANDIDATE_VERSION
FAKE_PASSWORD = 'FAKE-RESIDENTIAL-PASSWORD-T09-7Q4'


def fixture_doc(extra_rules=None, group_members=None, proxies_extra=''):
    members = group_members or ['A', 'B']
    rules = extra_rules or [
        'DOMAIN,d.test,DIRECT',
        'DOMAIN,p.test,原始',
        'DOMAIN,x.test,REJECT',
        'MATCH,原始',
    ]
    lines = [
        'proxies:',
        '- {name: A, type: http, server: 127.0.0.1, port: 39002}',
        '- {name: B, type: http, server: 127.0.0.1, port: 39003}',
    ]
    if proxies_extra:
        lines.extend(proxies_extra.rstrip().splitlines())
    lines += [
        'hosts:',
        '  d.test: 127.0.0.1',
        '  p.test: 127.0.0.1',
        '  x.test: 127.0.0.1',
        'proxy-groups:',
        '- name: 手动组',
        '  type: select',
        '  proxies: [%s]' % ', '.join(members),
        '- name: 原始',
        '  type: select',
        '  proxies: [B]',
        'rules:',
    ]
    lines.extend('- ' + rule for rule in rules)
    return '\n'.join(lines) + '\n'


class Evaluator:
    """Small deterministic evaluator for the rule forms emitted by T09.

    It is a test aid for the Linux structural matrix; the real Mihomo path
    matrix is exercised separately on Windows.
    """

    def __init__(self, payload):
        self.payload = payload
        self.rules = payload['rules']
        self.sub_rules = payload.get('sub-rules', {})
        self.proxies = {item['name']: item for item in payload.get('proxies', [])}
        self.groups = {item['name']: item for item in payload.get('proxy-groups', [])}

    def _expr(self, expr, domain, proc, network, ip):
        expr = expr.strip()
        if expr.startswith('(') and expr.endswith(')') and expr.count('(') == 1:
            expr = expr[1:-1].strip()
        if expr.startswith('NOT,'):
            return not self._expr(expr[4:], domain, proc, network, ip)
        if expr.startswith('DOMAIN,'):
            return expr.split(',', 1)[1].casefold() == (domain or '').casefold()
        if expr.startswith('NETWORK,'):
            return expr.split(',', 1)[1].upper() == network.upper()
        if expr.startswith('PROCESS-PATH,'):
            return bool(proc) and expr.split(',', 1)[1].casefold() == proc.casefold()
        if expr.startswith(('IP-CIDR,', 'IP-CIDR6,')):
            parts = expr.split(',')
            if not ip:
                return False
            try:
                return ipaddress.ip_address(ip) in ipaddress.ip_network(parts[1], strict=False)
            except ValueError:
                return False
        if expr.startswith(('DST-PORT,', 'SRC-PORT[')) or expr.startswith('DST-PORT,'):
            return False
        return False

    def _match(self, rule, domain, proc, network, ip):
        meta = config_model.rule_metadata(rule)
        kind = meta['kind']
        fields = meta['fields']
        target = meta['target']
        if kind in ('MATCH', 'FINAL'):
            return True
        if kind == 'DOMAIN':
            return fields[1].strip().casefold() == (domain or '').casefold()
        if kind == 'NETWORK':
            return fields[1].strip().upper() == network.upper()
        if kind == 'PROCESS-PATH':
            return bool(proc) and fields[1].strip().casefold() == proc.casefold()
        if kind in ('IP-CIDR', 'IP-CIDR6'):
            if not ip:
                return False
            try:
                return ipaddress.ip_address(ip) in ipaddress.ip_network(fields[1].strip(), strict=False)
            except ValueError:
                return False
        if kind in ('DST-PORT', 'SRC-PORT'):
            return False
        if kind == 'SUB-RULE':
            condition = ','.join(fields[1:meta['index']]).strip()
            # Condition is a parenthesized rule expression.
            return self._expr(condition, domain, proc, network, ip)
        if kind in ('AND',):
            condition = ','.join(fields[1:meta['index']]).strip()
            return self._and(condition, domain, proc, network, ip)
        return False

    def _and(self, condition, domain, proc, network, ip):
        text = condition.strip()
        if text.startswith('(') and text.endswith(')'):
            text = text[1:-1].strip()
        terms = []
        depth = 0
        start = 0
        for index, char in enumerate(text):
            if char == '(':
                depth += 1
            elif char == ')':
                depth -= 1
            elif char == ',' and depth == 0:
                terms.append(text[start:index].strip())
                start = index + 1
        terms.append(text[start:].strip())
        if not terms:
            return False
        for term in terms:
            if not term:
                continue
            term = term.strip()
            if term.startswith('(') and term.endswith(')'):
                term = term[1:-1].strip()
            if not self._expr(term, domain, proc, network, ip):
                return False
        return True

    def _target(self, target, domain, proc, network, ip, seen=None):
        seen = set() if seen is None else set(seen)
        target = target.strip()
        if target in ('DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'PASS-RULE', 'COMPATIBLE'):
            return target
        if target in seen:
            return 'LOOP'
        seen.add(target)
        node = self.proxies.get(target)
        if node is not None:
            dialer = node.get('dialer-proxy')
            if dialer:
                base = self._target(dialer, domain, proc, network, ip, seen)
                if base in ('DIRECT', 'REJECT', 'LOOP'):
                    return base
                return base + 'H'
            return target
        group = self.groups.get(target)
        if group is not None:
            members = group.get('proxies') or []
            if not members:
                return 'EMPTY'
            return self._target(members[0], domain, proc, network, ip, seen)
        return target

    def _eval_list(self, rules, domain, proc, network, ip):
        for rule in rules:
            if self._match(rule, domain, proc, network, ip):
                target = config_model.rule_metadata(rule)['target'].strip()
                if config_model.rule_metadata(rule)['kind'] == 'SUB-RULE':
                    return self._eval_list(
                        self.sub_rules.get(target, []), domain, proc, network, ip)
                return self._target(target, domain, proc, network, ip)
        return 'REJECT'

    def evaluate(self, domain, proc=None, network='tcp', ip=None):
        return self._eval_list(self.rules, domain, proc, network, ip)


class T09Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / 'data'
        self.valid_paths = set()
        self.yaml = self.dir / 'local.yaml'
        self.yaml.write_text(fixture_doc(), encoding='utf-8')
        self.core = t06.T06Core()

    def session(self, core=None, yaml_text=None, data=None):
        core = core or self.core
        if yaml_text is not None:
            self.yaml.write_text(yaml_text, encoding='utf-8')
        s = standalone.StandaloneSession(
            self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
            data_root=data or self.data, host_factory=core.host_factory,
            api_factory=core.api_factory, protector=cipher,
            fetcher=t06.NoNetworkFetcher(),
            path_validator=lambda path: path.casefold() in {p.casefold() for p in self.valid_paths})
        self.addCleanup(s.close)
        return s

    def profile(self, kind='http', server='127.0.0.1', port=39005, username='homeuser',
                password=FAKE_PASSWORD):
        return {'type': kind, 'server': server, 'port': port,
                'username': username, 'password': password}

    def prepared(self, yaml_text=None, data=None):
        s = self.session(yaml_text=yaml_text, data=data)
        state = s.import_local(self.yaml)
        self.assertEqual(state['status'], 'imported', state.get('error'))
        return s

    def connected_normal(self, mode='rule'):
        s = self.prepared()
        s.set_front('A')
        s.set_mode(mode)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        return s

    def add_app(self, s, path, policy):
        self.valid_paths.add(path)
        state = s.save_app(path, policy)
        self.assertEqual(state['error'], '', state.get('error'))
        return state


class RMatrix(T09Fixture):
    def expected_paths(self, mode, residential_enabled, residential_mode, policy):
        # Returns D/P/X result labels for one column of R01..R05.
        if not residential_enabled:
            if policy == 'original':
                return ['DIRECT', 'B', 'REJECT']
            if policy == 'residential':
                return ['REJECT', 'REJECT', 'REJECT']
            if mode == 'rule':
                return ['DIRECT', 'B', 'REJECT']
            if mode == 'global':
                return ['A', 'A', 'A']
            return ['DIRECT', 'DIRECT', 'DIRECT']
        if policy == 'original':
            return ['DIRECT', 'B', 'REJECT']
        if policy == 'residential':
            return ['AH', 'AH', 'AH']
        if residential_mode == 'rule':
            return ['DIRECT', 'AH', 'REJECT']
        return ['AH', 'AH', 'AH']

    def run_cell(self, mode, enabled, res_mode, policy, data=None):
        s = self.prepared(data=data)
        self.valid_paths.update({'C:\\Apps\\orig.exe', 'C:\\Apps\\home.exe'})
        s.set_front('A')
        s.set_mode(mode)
        if enabled:
            self.assertEqual(s.save_residential(self.profile())['error'], '')
            self.assertEqual(s.set_residential(True, res_mode)['error'], '')
        if policy == 'original':
            self.assertEqual(s.save_app('C:\\Apps\\orig.exe', 'original')['error'], '')
        elif policy == 'residential':
            self.assertEqual(s.save_app('C:\\Apps\\home.exe', 'residential')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(s.api.payload['mode'], 'rule')
        evaluator = Evaluator(s.api.payload)
        proc = None
        if policy == 'original':
            proc = 'C:\\Apps\\orig.exe'
        elif policy == 'residential':
            proc = 'C:\\Apps\\home.exe'
        # A process policy only applies when the request comes from that EXE.
        results = []
        for domain in ('d.test', 'p.test', 'x.test'):
            results.append(evaluator.evaluate(domain, proc=proc))
        return s, results

    def test_t09_a_r01_r05_first_three_columns(self):
        table = []
        for mode, enabled, res_mode, label in (
                ('rule', False, 'rule', 'R01-normal-rule'),
                ('global', False, 'rule', 'R02-normal-global'),
                ('direct', False, 'rule', 'R03-normal-direct'),
                ('rule', True, 'rule', 'R04-residential-rule'),
                ('global', True, 'global', 'R05-residential-global')):
            row = {}
            for policy in ('default', 'original', 'residential'):
                s, results = self.run_cell(mode, enabled, res_mode, policy,
                                          data=self.dir / 'cell-{}-{}'.format(label, policy))
                expected = self.expected_paths(mode, enabled, res_mode, policy)
                self.assertEqual(results, expected,
                                 '{} {}: {} != {}'.format(label, policy, results, expected))
                row[policy] = results
                s.disconnect()
                s.close()
            table.append({'row': label, 'default': row['default'],
                          'original': row['original'], 'residential': row['residential']})
        record('T09-A-matrix-structure.json', {
            'cells': 15, 'requests_per_cell': 3, 'table': table,
            'evaluated_with': 'compiled rule evaluator (Linux); real Mihomo matrix requires Windows'})
        record('T09-A-r-matrix.json', {
            'R01': ['DIRECT', 'B', 'REJECT'],
            'R02': ['A', 'A', 'A'],
            'R03': ['DIRECT', 'DIRECT', 'DIRECT'],
            'R04': ['DIRECT', 'AH', 'REJECT'],
            'R05': ['AH', 'AH', 'AH'],
            'cells': 15, 'min_new_tcp_requests': 45,
            'linux_compiled_rule_eval': True, 'real_core_verified': False})

    def test_t09_a_callback_is_exact_and_rejects_non_callback(self):
        s = self.prepared()
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        rules = s.api.payload['rules']
        port = state['port']
        control = s.host.control_port
        allow = rules[0]
        self.assertTrue(allow.startswith('AND,'))
        self.assertIn('(NETWORK,TCP)', allow)
        self.assertIn('(DOMAIN,localhost)', allow)
        self.assertIn('(IP-CIDR,127.0.0.1/32,no-resolve)', allow)
        self.assertIn('(DST-PORT,80/443/1024-65535)', allow)
        for own_port in (port, control):
            if own_port in (80, 443) or 1024 <= own_port <= 65535:
                self.assertIn('(NOT,((DST-PORT,{})))'.format(own_port), allow)
        self.assertEqual(rules[1], 'DOMAIN,localhost,REJECT')
        self.assertLess(rules.index('DOMAIN,localhost,REJECT'),
                        rules.index('PROCESS-PATH,C:\\Apps\\orig.exe,REJECT')
                        if 'PROCESS-PATH,C:\\Apps\\orig.exe,REJECT' in rules else 2)
        # A numeric loopback address is not the exact domain condition.
        self.assertNotIn('DOMAIN,127.0.0.1,DIRECT', rules)
        self.assertNotIn('DOMAIN-SUFFIX,localhost', ' '.join(rules))
        record('T09-A-callback-rules.json', {
            'callback_rule_count': 2, 'own_port_excluded': True,
            'domain_localhost_only': True, 'no_domain_suffix_loopback': True,
            'numeric_ip_not_exempted': True, 'port_range_kept': '80/443/1024-65535'})
        s.disconnect()
        s.close()

    def test_t09_a_private_local_callback_order_own_ports_and_udp_guard(self):
        path = 'C:\\Apps\\home.exe'
        self.valid_paths.add(path)
        # Residential global: callback first, app rule next, local exceptions,
        # then default public routing; the residential EXE does not inherit
        # the private-network DIRECT exception.
        s = self.prepared(data=self.dir / 'private-order')
        self.assertEqual(s.set_front('A')['error'], '')
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'global')['error'], '')
        self.assertEqual(s.save_app(path, 'residential')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        payload = s.api.payload
        rules = payload['rules']
        self.assertTrue(rules[0].startswith('AND,'))
        self.assertEqual(payload.get('hosts', {}).get('localhost'), '127.0.0.1')
        process_rule = rules.index('PROCESS-PATH,' + path + ',__rh_home_front')
        local_rule = rules.index('IP-CIDR,10.0.0.0/8,DIRECT,no-resolve')
        front_rule = rules.index('NETWORK,TCP,__rh_home_front')
        reject_rule = rules.index('MATCH,REJECT')
        self.assertLess(process_rule, local_rule)
        self.assertLess(local_rule, front_rule)
        self.assertLess(front_rule, reject_rule)
        self.assertLess(0, process_rule)
        evaluator = Evaluator(payload)
        self.assertEqual(evaluator.evaluate('private.test', proc=None, ip='10.1.2.3'),
                         'DIRECT')
        self.assertEqual(evaluator.evaluate('private.test', proc=path, ip='10.1.2.3'),
                         'AH')
        self.assertEqual(evaluator.evaluate('public.test', proc=None, ip='203.0.113.7'),
                         'AH')
        s.disconnect()
        s.close()

        # Callback rules also protect application policies while residential is
        # off, but ordinary T06 no-app payloads stay byte-for-byte compatible.
        s2 = self.prepared(data=self.dir / 'apps-callback')
        self.assertEqual(s2.save_app(path, 'original')['error'], '')
        self.assertTrue(s2.connect(0)['connected'])
        off_rules = s2.api.payload['rules']
        self.assertTrue(off_rules[0].startswith('AND,'))
        self.assertEqual(off_rules[1], 'DOMAIN,localhost,REJECT')
        self.assertEqual(s2.api.payload.get('hosts', {}).get('localhost'), '127.0.0.1')
        s2.disconnect()
        s2.close()

        # 1023 is outside the callback port range; 1024 is included. Listener
        # port and own ports are always excluded, even if supplied directly.
        for port, expect in ((1023, False), (1024, True)):
            builder = rp.PolicyBuilder(
                s.model, port=port, normal_mode='rule', residential_enabled=True,
                residential_mode='rule', residential_front='A',
                profile=self.profile(), apps=[], path_validator=lambda p: True)
            compiled = builder.compile(s.model)
            allow = compiled['rules'][0]
            self.assertEqual('(NOT,((DST-PORT,{})))'.format(port) in allow, expect)
        builder = rp.PolicyBuilder(
            s.model, port=17890, own_ports=[80, 1024], normal_mode='rule',
            residential_enabled=True, residential_mode='rule',
            residential_front='A', profile=self.profile(), apps=[],
            path_validator=lambda p: True)
        allow = builder.compile(s.model)['rules'][0]
        self.assertIn('(NOT,((DST-PORT,80)))', allow)
        self.assertIn('(NOT,((DST-PORT,1024)))', allow)

        # Residential rule transforms each proxy rule into chain + immediate
        # same-condition REJECT so non-UDP fallback cannot reach DIRECT.
        s3 = self.prepared(data=self.dir / 'udp-rule')
        self.valid_paths.add('C:\\Apps\\orig.exe')
        self.assertEqual(s3.save_residential(self.profile())['error'], '')
        self.assertEqual(s3.set_residential(True, 'rule')['error'], '')
        self.assertTrue(s3.connect(0)['connected'])
        rule_list = s3.api.payload['rules']
        chain_index = next(i for i, rule in enumerate(rule_list)
                           if config_model.rule_metadata(rule)['target'].startswith(
                               rp.RESIDENTIAL_PREFIX + 'rule_'))
        first = config_model.rule_metadata(rule_list[chain_index])
        second = config_model.rule_metadata(rule_list[chain_index + 1])
        self.assertEqual(second['target'].strip(), 'REJECT')
        self.assertEqual(first['fields'][:first['index']], second['fields'][:second['index']])
        for group in s3.api.payload.get('proxy-groups', []):
            for member in group.get('proxies', []):
                self.assertFalse(member.startswith(rp.RESIDENTIAL_PREFIX))
        s3.disconnect()
        s3.close()
        record('T09-A-boundaries-structural.json', {
            'order': ['callback', 'app-specific', 'local-exceptions', 'default'],
            'private_default_direct': True, 'private_residential_exe_chain': True,
            'callback_when_apps_residential_off': True,
            'port_1023_outside_1024_inside': True,
            'own_ports_excluded': True,
            'udp_duplicate_reject': True,
            'localhost_pinned_in_memory_hosts': True,
            'structured_eval_only': True,
        })


class MultipleResidences(T09Fixture):
    def test_legacy_record_and_independent_credentials(self):
        s = self.prepared()
        old = dict(rp.empty_config(), profile=self.profile(), mode='global')
        path = self.data / 'residential.bin'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(cipher(json.dumps(old).encode(), False))
        s._load_residential()
        self.assertEqual(s.state()['residential']['profile']['id'], 'legacy')
        self.assertTrue(s.save_residential(dict(self.profile(password=''), profileId=''))['error'])
        a = s.save_residential(dict(self.profile(password='second-secret'), profileId='', name='备用'))
        self.assertFalse(a['error'], a['error'])
        self.assertNotIn('second-secret', str(a))
        self.assertNotIn(FAKE_PASSWORD, str(a))
        self.assertNotIn(b'second-secret', path.read_bytes())
        active, backup = a['residential']['profiles']
        self.assertEqual(active['id'], 'legacy')
        key = backup['id']
        self.assertTrue(s.save_residential(dict(self.profile(password='', port=31555), profileId=key))['error'])
        self.assertFalse(s.save_residential(dict(self.profile(password=''), profileId=key, name='新名称'))['error'])
        s.handle(dict(action='switch_residential', profileId=key))
        config = s.residential_store.load()
        self.assertEqual(config['profile']['password'], 'second-secret')
        self.assertEqual(config['alternates'][0]['profile']['password'], FAKE_PASSWORD)
        self.assertEqual(config['profileName'], '新名称')
        self.assertEqual(config['mode'], 'global')
        self.assertFalse(config['enabled'])
        for action in ('switch_residential', 'remove_residential', 'save_residential'):
            self.assertTrue(s.handle(dict(action=action, profileId='missing', **self.profile()))['error'])
        self.assertEqual(s.residential_store.load(), config)
        s.close()
        other = self.session()
        self.assertEqual(other.state()['residential']['profile']['id'], key)
        r = other.handle(dict(action='remove_residential', profileId=key))
        self.assertEqual(r['residential']['profile']['id'], 'legacy')
        r = other.handle(dict(action='remove_residential', profileId='legacy'))
        self.assertEqual(r['residential']['profiles'], [])
        self.assertFalse(other.residential_store.load()['profile'])

    def test_live_rollback_and_locks(self):
        from unittest.mock import patch
        s = self.connected_normal()
        old = s.save_residential(self.profile())['residential']['profile']['id']
        self.assertFalse(s.set_residential(True, 'global')['error'])
        before = self.core.load_calls
        self.assertTrue(s.handle(dict(action='remove_residential', profileId=old))['error'])
        result = s.save_residential(dict(self.profile(port=39009, password='second-secret'), profileId=''))
        key = result['residential']['profiles'][1]['id']
        self.assertEqual(self.core.load_calls, before)
        self.assertNotIn('second-secret', str(s.api.payload))
        with patch.object(s.residential_store, 'save', side_effect=rp.StoreError('fixture')):
            result = s.handle(dict(action='switch_residential', profileId=key))
        self.assertTrue(result['error'])
        self.assertTrue(result['connected'])
        self.assertEqual(result['residential']['profile']['id'], old)
        self.assertEqual(s.residential_store.load()['profileId'], old)
        self.assertNotIn('second-secret', str(s.api.payload))
        result = s.handle(dict(action='switch_residential', profileId=key))
        self.assertFalse(result['error'], result['error'])
        self.assertTrue(result['residential']['loaded'])
        self.assertEqual(result['residential']['mode'], 'global')
        self.assertEqual(s.residential_store.load()['profileId'], key)
        self.assertNotIn(FAKE_PASSWORD, str(s.api.payload))
        self.assertFalse(s.handle(dict(action='remove_residential', profileId=old))['error'])
        self.assertTrue(s.state()['residential']['loaded'])

    def test_damaged_list_is_never_overwritten(self):
        s = self.prepared()
        s.save_residential(self.profile())
        path = self.data / 'residential.bin'
        data = json.loads(cipher(path.read_bytes(), True))
        for bad in ([dict(id=data['profileId'], profile=self.profile())], [None], 'broken'):
            data['alternates'] = bad
            raw = cipher(json.dumps(data).encode(), False)
            path.write_bytes(raw)
            s._load_residential()
            self.assertTrue(s.save_residential(self.profile())['error'])
            self.assertEqual(path.read_bytes(), raw)


class ResidentialStoreAndAuth(T09Fixture):
    def test_profile_encrypted_keep_password_and_identity_change(self):
        s = self.prepared()
        state = s.save_residential(self.profile())
        self.assertEqual(state['error'], '', state.get('error'))
        res = state['residential']
        self.assertTrue(res['configured'])
        self.assertFalse(res['enabled'])
        self.assertNotIn(FAKE_PASSWORD, str(res))
        self.assertEqual(res['profile']['type'], 'http')
        self.assertEqual(res['profile']['server'], '127.0.0.1')
        self.assertTrue(res['profile']['hasPassword'])
        raw = (self.data / 'residential.bin').read_bytes()
        self.assertNotIn(FAKE_PASSWORD.encode(), raw)
        self.assertNotIn(FAKE_PASSWORD, json.dumps(state, ensure_ascii=False))
        # Same identity + blank password keeps the existing password.
        keep = s.save_residential({'type': 'http', 'server': '127.0.0.1', 'port': 39005,
                                   'username': 'homeuser', 'password': ''})
        self.assertEqual(keep['error'], '')
        self.assertTrue(keep['residential']['profile']['hasPassword'])
        # Protocol/address/port/username changes must not reuse old password.
        for change in (
                {'type': 'https'}, {'type': 'socks5'},
                {'server': '127.0.0.2'}, {'port': 39006},
                {'username': 'otheruser'}):
            data = dict(self.profile())
            data['password'] = ''
            data.update(change)
            state = s.save_residential(data)
            self.assertNotEqual(state['error'], '')
            self.assertIn('密码', state['error'])
            self.assertNotIn(FAKE_PASSWORD, state['error'])
        # New identity with a new password is accepted.
        data = dict(self.profile(port=39006, username='otheruser',
                                 password='FAKE-NEW-PASSWORD-T09-1Z9'))
        state = s.save_residential(data)
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertTrue(state['residential']['profile']['hasPassword'])
        # Invalid protocol/port/server rejected sanitized.
        bad = self.profile()
        bad['type'] = 'ftp'
        self.assertNotEqual(s.save_residential(bad)['error'], '')
        bad = self.profile()
        bad['port'] = 70000
        self.assertNotEqual(s.save_residential(bad)['error'], '')
        bad = self.profile()
        bad['server'] = 'http://example.invalid/path'
        self.assertNotEqual(s.save_residential(bad)['error'], '')
        record('T09-B-profile-encrypted.json', {
            'password_in_state': False, 'password_in_residential_bin': False,
            'password_kept_on_same_identity': True,
            'password_rejected_on_identity_change': True,
            'new_identity_password_accepted': True,
            'invalid_fields_rejected': True, 'dpapi_test_protector': 'cipher'})
        s.close()

    def test_profile_cannot_be_edited_while_residential_enabled(self):
        s = self.prepared()
        self.valid_paths.add('C:\\Apps\\home.exe')
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.save_app('C:\\Apps\\home.exe', 'residential')['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        state = s.save_residential(self.profile(port=39099))
        self.assertNotEqual(state['error'], '')
        self.assertIn('关闭', state['error'])
        # Disabled again allows editing and state remains encrypted.
        self.assertEqual(s.set_residential(False)['error'], '')
        self.assertEqual(s.save_residential(self.profile(port=39099))['error'], '')
        record('T09-B-edit-locked.json', {'edit_while_enabled': False,
                                          'edit_after_disable': True})
        s.close()

    def test_protocols_and_correct_wrong_auth_fail_closed(self):
        # Construct profiles for HTTP, HTTPS and SOCKS5; compiler emits matching
        # Mihomo node types/tls and credentials, never plaintext files.
        for kind, expected_type, tls in (
                ('http', 'http', None), ('https', 'http', True), ('socks5', 'socks5', None)):
            with self.subTest(kind=kind):
                data = self.dir / ('data-' + kind)
                s = self.prepared()
                s.data = data  # no-op reference; actual session below uses own data
                s.close()
                tmp_session = standalone.StandaloneSession(
                    self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
                    data_root=data, host_factory=self.core.host_factory,
                    api_factory=self.core.api_factory, protector=cipher,
                    fetcher=t06.NoNetworkFetcher(),
                    path_validator=lambda path: path.casefold() in {p.casefold() for p in self.valid_paths})
                self.addCleanup(tmp_session.close)
                tmp_session.import_local(self.yaml)
                self.assertEqual(tmp_session.save_residential(
                    self.profile(kind=kind))['error'], '')
                self.assertEqual(tmp_session.set_residential(True, 'global')['error'], '')
                tmp_session.set_front('A')
                state = tmp_session.connect(0)
                self.assertTrue(state['connected'], state.get('error'))
                payload = tmp_session.api.payload
                extras = [p for p in payload['proxies']
                          if p['name'].startswith('__rh_home_')]
                self.assertEqual(len(extras), 1)
                node = extras[0]
                self.assertEqual(node['type'], expected_type)
                self.assertEqual(node['server'], '127.0.0.1')
                self.assertEqual(node['port'], 39005)
                self.assertEqual(node.get('username'), 'homeuser')
                self.assertEqual(node.get('password'), FAKE_PASSWORD)
                self.assertEqual(node.get('dialer-proxy'), 'A')
                self.assertEqual(node.get('tls'), tls)
                self.assertFalse(node.get('udp'))
                self.assertEqual(node.get('skip-cert-verify'), False if kind == 'https' else None)
                # No plaintext credential in diagnostic/state/error or files.
                rendered = json.dumps(state, ensure_ascii=False)
                self.assertNotIn(FAKE_PASSWORD, rendered)
                for path in data.rglob('*'):
                    if path.is_file():
                        self.assertNotIn(FAKE_PASSWORD.encode(), path.read_bytes())
                # Wrong auth / unreachable exit remains non-direct: generated
                # node has no DIRECT fallback and rules reject unsupported UDP.
                rules = payload['rules']
                self.assertIn('MATCH,REJECT', rules)
                tmp_session.disconnect()
                tmp_session.close()
        record('T09-B-protocols.json', {
            'http_type': 'http', 'https_type': 'http+tls', 'socks5_type': 'socks5',
            'credentials_in_state_files': 0, 'fallback': 'REJECT/no DIRECT fallback'})

    def test_persistence_restart_corruption_and_password_scan(self):
        data = self.dir / 'restart-data'
        path = 'C:\\Apps\\restart.exe'
        self.valid_paths.add(path)
        s = self.session(data=data)
        self.assertEqual(s.import_local(self.yaml)['status'], 'imported')
        payload_cmd = {
            'action': 'save_residential', 'type': 'socks5', 'server': '127.0.0.1',
            'port': 39005, 'username': 'homeuser', 'password': FAKE_PASSWORD}
        st = s.handle(payload_cmd)
        self.assertEqual(st.get('error', ''), '', st.get('error'))
        st = s.handle({'action': 'save_app', 'path': path, 'policy': 'residential'})
        self.assertEqual(st.get('error', ''), '', st.get('error'))
        st = s.handle({'action': 'set_residential', 'enabled': True, 'mode': 'global'})
        self.assertEqual(st.get('error', ''), '', st.get('error'))
        st = s.handle({'action': 'connect', 'port': 0})
        self.assertTrue(st.get('connected'), st.get('error'))
        st = s.handle({'action': 'disconnect'})
        self.assertFalse(st.get('connected'))
        rendered = [json.dumps(st, ensure_ascii=False)]
        self.assertNotIn(FAKE_PASSWORD, rendered[-1])
        s.close()

        # Restart: encrypted state reloads, no secret is returned, and a blank
        # password on the same identity keeps the persisted credential.
        s2 = self.session(data=data)
        st = s2.state()
        rendered.append(json.dumps(st, ensure_ascii=False))
        self.assertEqual(st['residential']['status'], 'saved')
        self.assertTrue(st['residential']['configured'])
        self.assertTrue(st['residential']['enabled'])
        self.assertEqual(st['residential']['mode'], 'global')
        self.assertEqual(st['residential']['profile']['type'], 'socks5')
        self.assertTrue(st['residential']['profile']['hasPassword'])
        self.assertEqual([a['path'] for a in st['apps']], [path])
        self.assertEqual(s2.residential_config['profile']['password'], FAKE_PASSWORD)
        self.assertEqual(s2.import_local(self.yaml)['status'], 'imported')
        self.assertEqual(s2.set_residential(False)['error'], '')
        keep = s2.save_residential({
            'type': 'socks5', 'server': '127.0.0.1', 'port': 39005,
            'username': 'homeuser', 'password': ''})
        self.assertEqual(keep.get('error', ''), '', keep.get('error'))
        self.assertEqual(s2.residential_config['profile']['password'], FAKE_PASSWORD)
        rendered.append(json.dumps(keep, ensure_ascii=False))
        self.assertNotIn(FAKE_PASSWORD, rendered[-1])
        # Enable again and verify the chain compiles with the restored secret
        # in memory while no on-disk file contains the plaintext.
        self.assertEqual(s2.set_residential(True, 'global')['error'], '')
        self.assertEqual(s2.set_front('A')['error'], '')
        cst = s2.connect(0)
        self.assertTrue(cst['connected'], cst.get('error'))
        rendered.append(json.dumps(cst, ensure_ascii=False))
        node = next(p for p in s2.api.payload['proxies']
                    if p['name'] == rp.FRONT_EXIT_NAME)
        self.assertEqual(node['password'], FAKE_PASSWORD)
        self.assertEqual(node['type'], 'socks5')
        s2.disconnect()
        s2.close()

        persisted_hits = 0
        scanned_files = 0
        for file_path in data.rglob('*'):
            if file_path.is_file():
                scanned_files += 1
                if FAKE_PASSWORD.encode('utf-8') in file_path.read_bytes():
                    persisted_hits += 1
        self.assertEqual(persisted_hits, 0)
        state_hits = sum(1 for text in rendered if FAKE_PASSWORD in text)
        self.assertEqual(state_hits, 0)
        # Corrupted encrypted state must fail closed and never authorize edits.
        store_file = data / 'residential.bin'
        self.assertTrue(store_file.is_file())
        store_file.write_bytes(b'corrupt-residential-store')
        s3 = self.session(data=data)
        st = s3.state()
        self.assertEqual(st['residential']['status'], 'error')
        self.assertEqual(st['residential']['error'], st['residential']['message'])
        self.assertNotEqual(s3.save_residential(self.profile())['error'], '')
        self.assertEqual(s3.import_local(self.yaml)['status'], 'imported')
        failed = s3.connect(0)
        self.assertFalse(failed['connected'])
        self.assertNotEqual(failed.get('error', ''), '')
        s3.close()
        record('T09-B-persistence-scan.json', {
            'restart_profile_reloaded': True, 'restart_enabled_apps_reloaded': True,
            'blank_password_kept_across_restart': True,
            'persisted_plaintext_password_hits': persisted_hits,
            'rendered_state_plaintext_password_hits': state_hits,
            'scanned_data_files': scanned_files,
            'scanned_locations_redacted': True,
            'temporary_and_log_files': 'fixture data tree scanned; OS temp outside fixture not auto-scanned',
            'corrupt_store_failed_closed': True,
            'evidence_plaintext_scan': 'only counts recorded'})

    def test_fake_auth_failure_rules_have_no_direct_or_single_front_bypass(self):
        # Simulate the routing shape after an exit auth failure: the chain
        # node is the residential exit behind the front; the following match
        # rule is REJECT, never DIRECT. A front-only path is not emitted.
        s = self.prepared()
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'global')['error'], '')
        self.valid_paths.add('C:\\Apps\\home.exe')
        self.assertEqual(s.save_app('C:\\Apps\\home.exe', 'residential')['error'], '')
        s.set_front('A')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        rules = s.api.payload['rules']
        chain = [r for r in rules if r.startswith('NETWORK,TCP,')]
        self.assertEqual(chain, ['NETWORK,TCP,__rh_home_front'])
        self.assertEqual(rules[-1], 'MATCH,REJECT')
        # No rule targets front A directly in residential global default path.
        self.assertNotIn('NETWORK,TCP,A', rules)
        res_app_rules = [r for r in rules if r.startswith('PROCESS-PATH,C:\\Apps\\home.exe,')]
        self.assertEqual(res_app_rules,
                         ['PROCESS-PATH,C:\\Apps\\home.exe,__rh_home_front',
                          'PROCESS-PATH,C:\\Apps\\home.exe,REJECT'])
        self.assertNotIn('PROCESS-PATH,C:\\Apps\\home.exe,DIRECT', rules)
        # UDP is caught by the same path REJECT after a non-UDP exit.
        self.assertIn('PROCESS-PATH,C:\\Apps\\home.exe,REJECT', rules)
        record('T09-B-no-bypass.json', {
            'residential_global_chain': chain,
            'residential_only_app_reject_fallback': True,
            'front_direct_rule_absent': True,
            'udp_fallback_reject': True,
            'browser_effect': 'requires real Windows process/core test'})
        s.disconnect()
        s.close()


class AppPolicies(T09Fixture):
    def test_app_paths_exact_same_name_conflicts_missing_and_remove(self):
        s = self.prepared()
        first = 'C:\\Apps\\One\\same.exe'
        second = 'C:\\Apps\\Two\\same.exe'
        self.valid_paths.update({first, second})
        state = s.save_app(first, 'original')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(len(state['apps']), 1)
        self.assertEqual(state['apps'][0]['path'], first)
        state = s.save_app(second, 'residential')
        self.assertEqual(state['error'], '')
        self.assertEqual([a['path'] for a in state['apps']], [first, second])
        self.assertEqual({a['path']: a['policy'] for a in state['apps']},
                         {first: 'original', second: 'residential'})
        # Case-insensitive duplicate updates rather than creating two entries.
        state = s.save_app(first.upper(), 'residential')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(len(state['apps']), 2)
        self.assertEqual({a['path']: a['policy'] for a in state['apps']}[first],
                         'residential')
        # Missing path / invalid path / Firefox are rejected.
        state = s.save_app('C:\\Apps\\missing.exe', 'original')
        self.assertNotEqual(state['error'], '')
        self.assertIn('失效', state['error'])
        state = s.save_app('relative\\app.exe', 'original')
        self.assertNotEqual(state['error'], '')
        self.valid_paths.add('C:\\Apps\\firefox.exe')
        state = s.save_app('C:\\Apps\\firefox.exe', 'residential')
        self.assertNotEqual(state['error'], '')
        self.assertIn('Firefox', state['error'])
        # Remove one restores default; removing a missing stored app works.
        self.valid_paths.discard(first)
        stale_state = s.state()
        by_path = {a['path']: a for a in stale_state['apps']}
        self.assertTrue(by_path[first]['missing'])
        state = s.save_app(first, 'default')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual([a['path'] for a in state['apps']], [second])
        state = s.save_app(second, 'default')
        self.assertEqual(state['apps'], [])
        record('T09-C-app-paths.json', {
            'same_name_different_paths_kept': True, 'casefold_update': True,
            'missing_rejected_on_add': True, 'missing_marked_in_state': True,
            'firefox_deferred_T10': True, 'remove_restores_default': True})
        s.close()

    def test_nested_rules_original_branch_repeat_load_and_group_isolation(self):
        yaml_text = fixture_doc(extra_rules=[
            'DOMAIN,d.test,DIRECT',
            'DOMAIN,p.test,原始',
            'DOMAIN,x.test,REJECT',
            'SUB-RULE,(NETWORK,TCP),嵌套',
            'MATCH,原始',
        ])
        # Add a nested sub-rule definition to the fixture.
        yaml_text += '\n'
        model_parsed = {
            'proxies': [
                {'name': 'A', 'type': 'http', 'server': '127.0.0.1', 'port': 39002},
                {'name': 'B', 'type': 'http', 'server': '127.0.0.1', 'port': 39003}],
            'proxy-groups': [
                {'name': '手动组', 'type': 'select', 'proxies': ['A', 'B']},
                {'name': '原始', 'type': 'select', 'proxies': ['B']}],
            'sub-rules': {'嵌套': ['DOMAIN,x.test,REJECT', 'MATCH,原始']},
            'rules': [
                'DOMAIN,d.test,DIRECT', 'DOMAIN,p.test,原始', 'DOMAIN,x.test,REJECT',
                'SUB-RULE,(NETWORK,TCP),嵌套', 'MATCH,原始'],
        }
        model = config_model.normalize(model_parsed)
        profile = self.profile()
        apps = [{'path': 'C:\\Apps\\orig.exe', 'policy': 'original'},
                {'path': 'C:\\Apps\\home.exe', 'policy': 'residential'}]
        builder = rp.PolicyBuilder(
            model, port=17890, own_ports=[17890, 19000], normal_mode='rule',
            residential_enabled=True, residential_mode='rule',
            residential_front='A', profile=profile, apps=apps,
            path_validator=lambda path: True)
        payload = builder.compile(model)
        self.assertIn('嵌套', payload['sub-rules'])
        self.assertIn(rp.ORIGINAL_SUBREPORT, payload['sub-rules'])
        self.assertIn('__rh_home_orig_0', payload['sub-rules'])
        evaluator = Evaluator(payload)
        self.assertEqual(evaluator.evaluate('p.test', proc='C:\\Apps\\orig.exe'), 'B')
        self.assertEqual(evaluator.evaluate('p.test', proc='C:\\Apps\\home.exe'), 'AH')
        self.assertEqual(evaluator.evaluate('p.test'), 'BH')
        # Repeated compilation must be byte-for-byte stable (no chain stacking).
        again = rp.PolicyBuilder(
            model, port=17890, own_ports=[17890, 19000], normal_mode='rule',
            residential_enabled=True, residential_mode='rule',
            residential_front='A', profile=profile, apps=apps,
            path_validator=lambda path: True).compile(model)
        self.assertEqual(json.dumps(payload, sort_keys=True, ensure_ascii=False),
                         json.dumps(again, sort_keys=True, ensure_ascii=False))
        # Residential outputs never enter ordinary groups.
        for group in payload['proxy-groups']:
            for member in group.get('proxies', []):
                self.assertFalse(member.startswith(rp.RESIDENTIAL_PREFIX))
        for chain in [p for p in payload['proxies']
                      if p['name'].startswith(rp.RESIDENTIAL_PREFIX)]:
            self.assertNotIn(chain['name'], [m for g in payload['proxy-groups']
                                             for m in g.get('proxies', [])])
        record('T09-C-nested-repeat-isolation.json', {
            'nested_subrules_transformed': True,
            'original_branch_cloned': True,
            'repeat_compile_identical': True,
            'residential_exits_absent_from_groups': True})
        s = self.session()
        # Ensure the session path also survives repeated load cycles.
        self.assertEqual(s.import_local(self.yaml)['status'], 'imported')
        s.set_front('A')
        self.assertEqual(s.save_residential(profile)['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        rules1 = None
        for _ in range(3):
            state = s.connect(17890)
            self.assertTrue(state['connected'], state.get('error'))
            rules = s.api.payload['rules']
            extras = [p['name'] for p in s.api.payload['proxies']
                      if p['name'].startswith(rp.RESIDENTIAL_PREFIX)]
            if rules1 is None:
                rules1 = rules[1:]
                extras1 = extras
            else:
                # Own control/mixed ports are excluded from the callback rule.
                self.assertEqual(rules[1:], rules1)
                self.assertEqual(extras, extras1)
            s.disconnect()
        record('T09-C-repeat-connect.json', {
            'cycles': 3, 'rules_stable': True,
            'chain_proxy_count': len(extras1)})
        s.close()


class FailClosed(T09Fixture):
    def test_front_is_derived_only_from_final_proxy_rule(self):
        self.assertEqual(self.prepared().state()['residential']['front'], 'B')
        for target in ('DIRECT', '手动组'):
            session = self.prepared(fixture_doc(extra_rules=['MATCH,' + target]),
                                    data=self.dir / ('case-' + target))
            self.assertFalse(session.state()['residential']['front'])
            self.assertFalse(session.save_residential(self.profile())['error'])
            self.assertTrue(session.set_residential(True, 'global')['error'])
            self.assertFalse(session.set_front('B')['error'])
            self.assertFalse(session.set_residential(True, 'global')['error'])
            session.close()

    def test_save_failure_restores_live_policy(self):
        from unittest.mock import patch
        s = self.connected_normal()
        self.assertFalse(s.save_residential(self.profile())['error'])
        old_rules = list(s.api.payload['rules'])
        with patch.object(s.residential_store, 'save', side_effect=rp.StoreError('fixture')):
            state = s.set_residential(True, 'rule')
        self.assertTrue(state['error'])
        self.assertTrue(state['connected'])
        self.assertFalse(state['residential']['enabled'])
        self.assertEqual(s.api.payload['rules'], old_rules)
        self.assertFalse(s.residential_store.load()['enabled'])

    def test_disappearing_live_chain_disconnects(self):
        from unittest.mock import patch
        s = self.connected_normal()
        self.assertFalse(s.save_residential(self.profile())['error'])
        self.assertFalse(s.set_residential(True, 'global')['error'])
        proxies = s.api.proxies()
        del proxies[rp.FRONT_EXIT_NAME]
        s._next_readback = 0
        with patch.object(s.api, 'proxies', return_value=proxies):
            state = s.read()
        self.assertFalse(state['connected'])
        self.assertFalse(state['residential']['loaded'])
        self.assertEqual(state['status'], 'error')

    def test_dynamic_group_direct_and_cycle_or_invalid_front_rejected(self):
        # Dynamic/filtered group can resolve to DIRECT; residential compile must
        # reject rather than silently allowing a local dial to the exit.
        bad_model = config_model.normalize({
            'proxies': [
                {'name': 'A', 'type': 'http', 'server': '127.0.0.1', 'port': 39002},
                {'name': 'B', 'type': 'http', 'server': '127.0.0.1', 'port': 39003}],
            'proxy-groups': [
                {'name': '动态', 'type': 'url-test', 'url': 'http://127.0.0.1:9/d',
                 'interval': 3600, 'proxies': ['A', 'DIRECT']}],
            'rules': ['MATCH,动态'],
        })
        builder = rp.PolicyBuilder(
            bad_model, port=17890, normal_mode='rule', residential_enabled=True,
            residential_mode='rule', residential_front='A',
            profile=self.profile(), path_validator=lambda path: True)
        with self.assertRaises(config_model.ConfigError) as raised:
            builder.compile(bad_model)
        self.assertIn('DIRECT', str(raised.exception))
        # Filtered/dynamic group rejected too (cannot verify member set).
        filtered = config_model.normalize({
            'proxies': [
                {'name': 'A', 'type': 'http', 'server': '127.0.0.1', 'port': 39002},
                {'name': 'B', 'type': 'http', 'server': '127.0.0.1', 'port': 39003}],
            'proxy-groups': [
                {'name': 'G', 'type': 'select', 'include-all': True,
                 'filter': '^A'}],
            'rules': ['MATCH,G'],
        })
        with self.assertRaises(config_model.ConfigError):
            rp.PolicyBuilder(
                filtered, port=17890, residential_enabled=True,
                residential_mode='rule', residential_front='A',
                profile=self.profile(), path_validator=lambda path: True).compile(filtered)
        # Input cycles are rejected by the existing model before compilation.
        with self.assertRaises(config_model.ConfigError):
            config_model.normalize({
                'proxies': [{'name': 'A', 'type': 'http', 'server': '127.0.0.1', 'port': 1}],
                'proxy-groups': [
                    {'name': 'G1', 'type': 'select', 'proxies': ['G2']},
                    {'name': 'G2', 'type': 'select', 'proxies': ['G1']}],
                'rules': ['MATCH,G1'],
            })
        # Missing/removed front requires explicit selection, not silent DIRECT.
        s = self.prepared()
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'global')['error'], '')
        self.assertNotEqual(s.set_front('missing').get('error', ''), '')
        self.valid_paths.add('C:\\Apps\\home.exe')
        # No valid front is stored/derived if subscription has no proxies.
        no_proxy = self.dir / 'noproxy.yaml'
        no_proxy.write_text('proxies: []\nproxy-groups:\n- {name: G, type: select, proxies: [DIRECT]}\nrules:\n- MATCH,G\n',
                            encoding='utf-8')
        # config_model rejects group with DIRECT? group target DIRECT allowed, no proxies.
        s2 = self.session(data=self.dir / 'missing-front')
        state = s2.import_local(no_proxy)
        self.assertTrue(state['error'] or not state['residential']['front'])
        if not state['error']:
            self.assertFalse(s2.save_residential(self.profile())['error'])
            self.assertTrue(s2.set_residential(True, 'global')['error'])
        record('T09-C-unsafe-groups.json', {
            'dynamic_direct_rejected': True,
            'filtered_group_rejected': True,
            'cycle_rejected': True,
            'invalid_front_rejected': True})
        s.close()
        s2.close()

    def test_rollback_keeps_old_residential_config_and_apps(self):
        s = self.connected_normal('rule')
        self.valid_paths.update({'C:\\Apps\\orig.exe', 'C:\\Apps\\home.exe'})
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        self.assertEqual(s.save_app('C:\\Apps\\orig.exe', 'original')['error'], '')
        old_payload_rules = list(s.api.payload['rules'])
        old_cfg = copy.deepcopy(s.residential_config)
        # Fail the commit load; ConfigSession must roll back old app policy.
        self.core.fail_load_at = self.core.load_calls + 2
        state = s.save_app('C:\\Apps\\home.exe', 'residential')
        self.assertNotEqual(state['error'], '')
        self.assertTrue(state['connected'])
        self.assertEqual(s.residential_config['apps'], old_cfg['apps'])
        self.assertEqual(s.api.payload['rules'], old_payload_rules)
        self.assertEqual({a['path']: a['policy'] for a in state['apps']},
                         {'C:\\Apps\\orig.exe': 'original'})
        # Legacy normal modes remain available after disabling residential.
        state = s.set_residential(False)
        self.assertEqual(state['error'], '')
        self.assertFalse(state['residential']['enabled'])
        self.assertEqual(state['mode'], 'rule')
        state = s.set_mode('global')
        self.assertEqual(state['error'], '')
        self.assertEqual(state['mode'], 'global')
        state = s.set_mode('direct')
        self.assertEqual(state['mode'], 'direct')
        state = s.set_residential(True, 'rule')
        self.assertEqual(state['error'], '')
        self.assertNotEqual(s.set_mode('rule')['error'], '')
        state = s.set_residential(False)
        self.assertEqual(state['mode'], 'direct')
        roundtrip = {}
        for mode in ('rule', 'global', 'direct'):
            self.assertEqual(s.set_mode(mode)['error'], '')
            before = list(s.api.payload['rules'])
            self.assertEqual(s.set_residential(True, 'rule')['error'], '')
            active = s.state()
            self.assertEqual(active['mode'], mode)
            self.assertTrue(active['residential']['enabled'])
            self.assertTrue(active['residential']['loaded'])
            restored = s.set_residential(False)
            self.assertEqual(restored['error'], '', restored.get('error'))
            self.assertEqual(restored['mode'], mode)
            self.assertFalse(restored['residential']['enabled'])
            self.assertEqual(s.api.payload['rules'], before)
            roundtrip[mode] = True
        record('T09-C-rollback-modes.json', {
            'failed_app_change_rolled_back': True,
            'old_rules_preserved': True, 'old_apps_preserved': True,
            'normal_modes_restored': 'direct', 'rule_mode_roundtrip': roundtrip,
            'set_mode_paused_during_residential': True})
        s.disconnect()
        s.close()

    def test_cross_subscription_front_memory_and_dynamic_readback_fail_closed(self):
        first = self.dir / 'first.yaml'
        second = self.dir / 'second.yaml'
        first.write_text(fixture_doc(group_members=['A', 'B']), encoding='utf-8')
        second.write_text(fixture_doc(group_members=['A', 'B']), encoding='utf-8')
        s = self.session()
        id1 = s.import_local(first)['activeId']
        id2 = s.import_local(second)['activeId']
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'global')['error'], '')
        s.switch_subscription(id1)
        s.set_front('A')
        s.switch_subscription(id2)
        s.set_front('B')
        s.switch_subscription(id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(s.api.payload['rules'][-2], 'NETWORK,TCP,__rh_home_front')
        self.assertEqual([p for p in s.api.payload['proxies']
                          if p['name'] == '__rh_home_front'][0]['dialer-proxy'], 'A')
        # Switch subscription: use that subscription's own remembered front B.
        state = s.switch_subscription(id2)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(state['residential']['front'], 'B')
        node = [p for p in s.api.payload['proxies']
                if p['name'] == '__rh_home_front'][0]
        self.assertEqual(node['dialer-proxy'], 'B')
        # Simulate a dynamic target group readback becoming DIRECT.
        s.api._group_state['原始']['now'] = 'DIRECT'
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('住宅', state['error'])
        record('T09-B-cross-sub-front.json', {
            'front_per_subscription': True, 'front_changed_without_bleed': True,
            'dynamic_direct_readback_disconnected': True})
        s.close()


    def test_t09_c_live_chain_missing_or_in_group_rejected(self):
        s = self.prepared()
        path = 'C:\\Apps\\home.exe'
        self.valid_paths.add(path)
        builder = rp.PolicyBuilder(
            s.model, port=17890, normal_mode='rule', residential_enabled=True,
            residential_mode='global', residential_front='A',
            profile=self.profile(),
            apps=[{'path': path, 'policy': 'residential'}],
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths})
        payload = builder.compile(s.model)
        proxies = {item['name']: {'name': item['name']}
                   for item in payload.get('proxies', [])}
        builder.validate_live_chain(s.model, {}, proxies)
        missing = dict(proxies)
        missing.pop(rp.FRONT_EXIT_NAME)
        with self.assertRaises(config_model.ConfigError) as caught:
            builder.validate_live_chain(s.model, {}, missing)
        self.assertEqual(caught.exception.code, 'readback')
        injected = dict(proxies)
        injected['手动组'] = {'name': '手动组', 'all': ['A', rp.FRONT_EXIT_NAME]}
        with self.assertRaises(config_model.ConfigError) as caught:
            builder.validate_live_chain(s.model, {}, injected)
        self.assertEqual(caught.exception.code, 'readback')
        record('T09-C-live-chain-readback.json', {
            'missing_chain_rejected': True, 'chain_in_ordinary_group_rejected': True,
            'code': 'readback',
        })


class AuthHome(socketserver.StreamRequestHandler):
    """One local target only. Record decisions, never credentials."""
    timeout = 6

    def handle(self):
        import base64
        server = self.server
        def take(n):
            data = self.rfile.read(n)
            if len(data) != n:
                raise EOFError
            return data

        try:
            if server.protocol == 'socks5':
                if take(1) != b'\x05' or 2 not in take(take(1)[0]):
                    return
                self.wfile.write(b'\x05\x02')
                version, user, password = take(1), take(take(1)[0]), take(take(1)[0])
                good = version == b'\x01' and (user, password) == server.auth
                server.requests.append(good)
                self.wfile.write(b'\x01' + bytes([not good]))
                if not good or take(3) != b'\x05\x01\x00':
                    return
                kind = take(1)[0]
                take(take(1)[0] if kind == 3 else {1: 4, 4: 16}[kind])
                port = int.from_bytes(take(2), 'big')
                reply = b'\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00'
            else:
                line = self.rfile.readline(4096)
                if not line.startswith(b'CONNECT '):
                    return
                port = int(line.split()[1].rsplit(b':', 1)[1])
                good = False
                for _ in range(64):
                    header = self.rfile.readline(4096)
                    if header == b'\r\n':
                        break
                    if header.lower().startswith(b'proxy-authorization:'):
                        good = header.split()[1:] == [b'Basic', base64.b64encode(b':'.join(server.auth))]
                server.requests.append(good)
                if not good:
                    self.wfile.write(b'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n')
                    return
                reply = b'HTTP/1.1 200 OK\r\n\r\n'
            if port != server.target_port:
                return
            self.wfile.write(reply)
            request = self.rfile.readline(4096)
            if not request.startswith(b'GET /probe'):
                return
            with socket.create_connection(('127.0.0.1', port), timeout=3) as upstream:
                upstream.sendall(request + b'Host: localhost\r\nX-Via: H\r\nConnection: close\r\n\r\n')
                while True:
                    chunk = upstream.recv(4096)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (OSError, EOFError):
            return


class RealCoreT09(T09Fixture):
    @unittest.skipUnless(os.name == 'nt' and (t05.PACKAGE / 'residential_policy.py').is_file(),
                         'T09 Windows package required')
    def test_packaged_residential_entry_and_dpapi_restart(self):
        import hashlib
        import secrets
        package = t05.PACKAGE.resolve()
        for name in ('standalone.py', 'residential_policy.py', 'system_proxy.py', 'core_host.py'):
            self.assertTrue((package / name).read_bytes() == (ROOT / 'windows' / name).read_bytes(), name)
        self.assertEqual(hashlib.sha256((package / 'mihomo' / CANDIDATE.name).read_bytes()).hexdigest(),
                         CANDIDATE_SHA256)
        secret = secrets.token_hex(16)
        env = dict(os.environ, RH_STANDALONE_DATA=str(self.data))
        def batch(commands):
            data = ''.join(json.dumps(c)+'\n' for c in commands).encode()
            result = subprocess.run([sys.executable, '-I', '-S', '-B', '-X', 'utf8',
                                     str(package / 'standalone.py')], input=data, cwd=package,
                                    env=env, capture_output=True, timeout=45)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(secret.encode() in result.stdout + result.stderr)
            replies = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(replies), len(commands))
            for reply in replies:
                self.assertFalse(reply['error'], reply['error'])
            return replies
        first = batch([{'action': 'import', 'source': str(self.yaml)},
                       {'action': 'set_front', 'node': 'A'},
                       dict(action='save_residential', **self.profile(password=secret)),
                       {'action': 'save_app', 'path': sys.executable, 'policy': 'residential'},
                       {'action': 'set_residential', 'enabled': True, 'mode': 'global'}])
        self.assertTrue(first[-1]['residential']['enabled'])
        added = batch([dict(action='save_residential', profileId='', name='Second',
                            **self.profile(port=39007, password=secret + '2'))])[0]
        first_id, second_id = [p['id'] for p in added['residential']['profiles']]
        self.assertEqual(first_id, first[-1]['residential']['profile']['id'])
        encrypted = (self.data / 'residential.bin').read_bytes()
        self.assertFalse(secret.encode() in encrypted)
        restored = json.loads(standalone.dpapi_protect(encrypted, True))
        self.assertTrue(restored['profile']['password'] == secret)
        self.assertTrue(restored['alternates'][0]['profile']['password'] == secret + '2')
        switched = batch([dict(action='switch_residential', profileId=second_id)])
        self.assertEqual(switched[0]['residential']['profile']['id'], second_id)
        second = batch([{'action': 'read'}, {'action': 'connect', 'port': 0},
                        {'action': 'read'}, {'action': 'disconnect'}])
        self.assertEqual(len(second[0]['apps']), 1)
        self.assertEqual(second[0]['residential']['profile']['id'], second_id)
        self.assertTrue(second[2]['connected'] and second[2]['residential']['loaded'])
        self.assertFalse(second[-1]['connected'])
        record('T09-packaged.json', dict(package=package.name, dpapi_roundtrip=True,
                                         restored_after_restart=True, loaded=True, disconnected=True))


    @unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(), 'Windows local candidate required')
    def test_udp_no_direct_fallback(self):
        # HTTP proxy nodes cannot carry UDP. The next rule intentionally
        # permits direct traffic to expose any unsupported-transport fallthrough.
        self.yaml.write_text(fixture_doc(extra_rules=['NETWORK,UDP,原始', 'MATCH,DIRECT']),
                             encoding='utf-8')
        session = standalone.StandaloneSession(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
                                                data_root=self.data, fetcher=t06.NoNetworkFetcher())
        self.addCleanup(session.close)
        self.assertEqual(session.import_local(self.yaml)['status'], 'imported')
        self.assertFalse(session.save_residential(self.profile())['error'])
        state = session.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        def probe(blocked):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as target, \
                    socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client, \
                    socket.create_connection(('127.0.0.1', port), timeout=3) as ctrl:
                target.bind(('127.0.0.1', 0))
                target.settimeout(1.2)
                client.bind(('127.0.0.1', 0))
                with ctrl.makefile('rb') as stream:
                    ctrl.sendall(b'\x05\x01\x00')
                    self.assertEqual(stream.read(2), b'\x05\x00')
                    ctrl.sendall(b'\x05\x03\x00\x01'+bytes(6))
                    reply = stream.read(10)
                    self.assertEqual(reply[:4], b'\x05\x00\x00\x01')
                    relay = int.from_bytes(reply[-2:], 'big')
                    addr = socket.inet_aton('127.0.0.1') + target.getsockname()[1].to_bytes(2, 'big')
                    client.sendto(b'\x00\x00\x00\x01'+addr+b'udp-loopback', ('127.0.0.1', relay))
                    if blocked:
                        with self.assertRaises(socket.timeout):
                            target.recv(4096)
                    else:
                        self.assertEqual(target.recv(4096), b'udp-loopback')
        probe(False)
        changed = session.set_residential(True, 'rule')
        self.assertFalse(changed['error'], changed['error'])
        probe(True)
        self.assertFalse(session.set_residential(False)['error'])
        probe(False)
        record('T09-A-udp.json', dict(transport='SOCKS5 UDP ASSOCIATE',
                                       before=True, residential_hits=0, after=True))


    @unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(), 'Windows local candidate required')
    def test_real_core_auth(self):
        import hashlib
        import secrets
        import ssl
        from unittest.mock import patch
        target = t05.StaticServer(t05.TargetHandler)
        front = t05.StaticServer(t06.T06ForwardHandler, marker='A')
        front.target_port = target.server_address[1]
        for srv in (target, front):
            t05.start_server(srv)
            self.addCleanup(srv.close)
        # Only the test core trusts this fixture. No user/machine certificate imports.
        cert, key = self.dir / 'fixture.crt', self.dir / 'fixture.key'
        cert.write_text(t06.GOOD_CERT, encoding='ascii')
        key.write_text(t06.GOOD_KEY, encoding='ascii')
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(t06.GOOD_CERT)).hexdigest()
        compiler = rp.PolicyBuilder.compile
        pin_fixture = False
        def compile_test(builder, model):
            payload = compiler(builder, model)
            if builder.residential_enabled and builder.profile['type'] == 'https':
                for node in payload['proxies']:
                    if node['name'].startswith(rp.RESIDENTIAL_PREFIX):
                        self.assertTrue(node['tls'])
                        self.assertFalse(node['skip-cert-verify'])
                        if pin_fixture:
                            node['fingerprint'] = pin
            return payload

        self.yaml.write_text(fixture_doc().replace('port: 39002', 'port: %d' % front.server_address[1]),
                             encoding='utf-8')
        secret = secrets.token_hex(20)
        results = []
        session = standalone.StandaloneSession(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
                                                data_root=self.data, fetcher=t06.NoNetworkFetcher())
        self.addCleanup(session.close)
        self.assertEqual(session.import_local(self.yaml)['status'], 'imported')
        self.assertFalse(session.set_front('A')['error'])
        state = session.connect(0)
        self.assertTrue(state['connected'], state['error'])
        port = state['port']
        with patch.object(rp.PolicyBuilder, 'compile', compile_test):
            for kind in ('http', 'socks5', 'https'):
                home = t05.StaticServer(AuthHome, marker='H')
                home.protocol = kind
                home.auth = (b'homeuser', secret.encode())
                home.target_port = front.target_port
                front.echo_port = home.server_address[1]
                if kind == 'https':
                    home.socket = ctx.wrap_socket(home.socket, server_side=True)
                t05.start_server(home)
                self.addCleanup(home.close)
                scenarios = [(True, False), (False, False), (True, False)]
                if kind == 'https':
                    scenarios.insert(0, (True, True))
                for good, untrusted in scenarios:
                    pin_fixture = kind == 'https' and not untrusted
                    state = session.save_residential(self.profile(kind, port=front.echo_port,
                                                     password=secret if good else secret+'x'))
                    self.assertFalse(state['error'], state['error'])
                    state = session.set_residential(True, 'global')
                    self.assertFalse(state['error'], state['error'])
                    # A real EXE-only policy overrides local exceptions, even for 127.0.0.1.
                    state = session.save_app(sys.executable, 'residential')
                    self.assertFalse(state['error'], state['error'])
                    self.assertNotIn(secret, json.dumps(state))
                    a, h, t = len(front.requests), len(home.requests), len(target.records)
                    ident = '/probe?id=auth-%d' % len(results)
                    try:
                        head, _ = t06.t06_proxy_get(port, front.target_port, '127.0.0.1', ident)
                    except OSError:
                        head = ''
                    path = front.requests[a:]
                    checks = home.requests[h:]
                    hits = target.records[t:]
                    info = dict(protocol=kind, valid=good, pinned=pin_fixture, decisions=checks,
                                front_count=len(path), hits=len(hits), success=head.startswith('HTTP/1.1 200'))
                    self.assertTrue(path and all(r['uri'].endswith(':'+str(front.echo_port))
                                                 for r in path), info)
                    if untrusted:
                        self.assertFalse(checks, info)
                        self.assertIn('failed to verify certificate', session.host._log_tail(4096))
                    else:
                        self.assertTrue(checks and all(result == good for result in checks), info)
                    self.assertEqual(info['success'], good and not untrusted, info)
                    self.assertEqual(hits, [{'path': ident, 'via': 'H'}] if good and not untrusted else [], info)
                    self.assertFalse(session.set_residential(False)['error'])
                    results.append(info)
                    for f in self.data.rglob('*'):
                        if f.is_file():
                            raw = f.read_bytes()
                            for encoding in ('ascii', 'utf-16-le'):
                                self.assertFalse(secret.encode(encoding) in raw, f.name)
        session.disconnect()
        session.close()
        record('T09-B-auth-real.json', {'results': results, 'plaintext_hits': 0})


    @unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(),
                         'real Mihomo core requires Windows and local candidate')
    def test_real_core_matrix_paths(self):
        target = t05.StaticServer(t05.TargetHandler)
        front_a = t05.StaticServer(t06.T06ForwardHandler, marker='A')
        front_b = t05.StaticServer(t06.T06ForwardHandler, marker='B')
        home = t05.StaticServer(t06.T06ForwardHandler, marker='H')
        for server in (target, front_a, front_b, home):
            t05.start_server(server)
            self.addCleanup(server.close)
        target_port = target.server_address[1]
        a_port = front_a.server_address[1]
        b_port = front_b.server_address[1]
        home_port = home.server_address[1]
        for front in (front_a, front_b, home):
            front.target_port = target_port
            # Dust residential hop is a valid CONNECT target; front handlers
            # relay the tunnel for the direct HTTP-proxy request to home.
            front.echo_port = home_port
        # Static hosts map to loopback before IP rules run. Resolve only on
        # direct dial so the global-mode local exception stays testable.
        dns = socketserver.UDPServer(('127.0.0.1', 0), t06.FixtureDNS)
        t05.start_server(dns)
        self.addCleanup(t05.t03.close_server, dns)
        content = re.sub(r'(?ms)^hosts:\n.*?^proxy-groups:', 'proxy-groups:', fixture_doc())
        content += ('dns:\n  enable: true\n  use-system-hosts: false\n'
                    '  nameserver: ["127.0.0.1:%d"]\n' % dns.server_address[1])
        content = content.replace('port: 39002', 'port: %d' % a_port)
        content = content.replace('port: 39003', 'port: %d' % b_port)
        path = self.dir / 'real.yaml'
        path.write_text(content, encoding='utf-8')
        s = standalone.StandaloneSession(
            CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION, data_root=self.data,
            fetcher=t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        self.assertEqual(s.import_local(path)['status'], 'imported')
        self.assertEqual(s.set_front('A')['error'], '')
        self.assertEqual(s.save_residential(self.profile(port=home_port))['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']

        # Two copies of the same client must match different full paths.
        clients = {}
        for policy in ('original', 'residential'):
            exe = self.dir / ('App ' + policy) / 'Probe.exe'
            exe.parent.mkdir()
            shutil.copyfile(sys.executable, exe)
            clients[policy] = str(exe)
            changed = s.save_app(str(exe), policy)
            self.assertEqual(changed['error'], '', changed['error'])

        def request(column, host, ident):
            route = '/probe?id=' + ident
            if column == 'default':
                try:
                    return t06.t06_proxy_get(port, target_port, host, route)[0].startswith('HTTP/1.1 200')
                except OSError:
                    return False
            # Keep the process alive while Mihomo looks up the TCP owner.
            code = (
                "import socket,sys\n"
                "s=socket.create_connection(('127.0.0.1',int(sys.argv[1])),timeout=6)\n"
                "try:\n"
                " s.sendall(sys.argv[2].encode('ascii'))\n"
                " print(int(s.recv(4096).startswith(b'HTTP/1.1 200')))\n"
                "except OSError: print(0)\n"
                "finally: s.close()")
            address = '%s:%s' % (host, target_port)
            req = ('GET http://%s%s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n'
                   % (address, route, address))
            env = dict(os.environ, PYTHONHOME=sys.base_prefix,
                       PATH=sys.base_prefix + os.pathsep + os.environ['PATH'])
            result = subprocess.run([clients[column], '-B', '-S', '-s', '-c', code, str(port), req],
                                    env=env, capture_output=True, timeout=12,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(result.stdout.strip(), [b'0', b'1'])
            return result.stdout.strip() == b'1'

        def alive():
            with socket.create_connection(('127.0.0.1', target_port), timeout=3) as sock:
                sock.sendall(b'GET /delay HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                self.assertIn(b'204', sock.recv(256))

        table = []
        def verify(column, host, ident, want):
            if want == 'reject':
                alive()
            nodes = (front_a, front_b, home)
            counts = [len(n.requests) for n in nodes]
            start = len(target.records)
            ok = request(column, host, ident)
            hits = target.records[start:]
            hops = ''.join(node.marker for node, count in zip(nodes, counts)
                           if len(node.requests) > count)
            trace = dict(id=ident, expected=want, hops=hops, success=ok, target_hits=len(hits))
            table.append(trace)
            self.assertEqual(ok, want != 'reject', trace)
            self.assertEqual(hops, '' if want in ('direct', 'reject') else want, trace)
            if want == 'reject':
                self.assertFalse(hits, trace)
                alive()
                trace['alive_before_after'] = True
            else:
                self.assertEqual(len(hits), 1, trace)
                self.assertTrue(hits[0]['path'].endswith('/probe?id=' + ident), trace)
                self.assertEqual(hits[0]['via'], '' if want == 'direct' else want[-1], trace)
                if want.endswith('H'):
                    first = front_a if want[0] == 'A' else front_b
                    hop = first.requests[counts[nodes.index(first)]]
                    self.assertEqual(hop['method'], 'CONNECT')
                    self.assertTrue(hop['uri'].endswith(':' + str(home_port)), trace)
                    trace['front_connect_to_home'] = True

        original = ['direct', 'B', 'reject']
        for label, mode, residential, defaults in (
                ('R01', 'rule', None, original), ('R02', 'global', None, ['A']*3),
                ('R03', 'direct', None, ['direct']*3),
                ('R04', 'rule', 'rule', ['direct', 'AH', 'reject']),
                ('R05', 'rule', 'global', ['AH']*3)):
            if residential:
                changed = s.set_residential(True, residential)
            else:
                changed = s.set_mode(mode)
            self.assertEqual(changed['error'], '', changed['error'])
            self.assertEqual(s.api.configs()['mode'], 'rule')
            for column, expected in [('default', defaults), ('original', original),
                                     ('residential', ['AH' if residential else 'reject']*3)]:
                for domain, want in zip(('d.test', 'p.test', 'x.test'), expected):
                    verify(column, domain, label + '-' + column + '-' + domain[0], want)
        self.assertEqual(len(table), 45)
        record('T09-A-real-matrix.json', {'matrix': table, 'new_tcp_requests': len(table)})
        verify('default', '127.0.0.1', 'loopback', 'direct')
        verify('residential', '127.0.0.1', 'protected-loopback', 'AH')
        verify('residential', 'localhost', 'exact-callback', 'direct')
        self.assertEqual(s.save_app(clients['original'], 'default')['error'], '')
        verify('original', 'x.test', 'removed', 'AH')
        switched = s.set_front('B')
        self.assertEqual(switched['residential']['front'], 'B')
        verify('residential', 'p.test', 'changed-front', 'BH')
        self.assertFalse(s.set_residential(False)['error'])
        self.assertFalse(s.set_residential(True, 'global')['error'])
        verify('default', 'x.test', 'remember-front', 'BH')
        # Switch between two real loopback HTTP exits on the same running core.
        other = t05.StaticServer(t06.T06ForwardHandler, marker='J')
        t05.start_server(other)
        self.addCleanup(other.close)
        other.target_port, other.echo_port = target_port, other.server_address[1]
        added = s.save_residential(dict(self.profile(port=other.echo_port), profileId='', name='Second'))
        self.assertFalse(added['error'], added['error'])
        original_id, new_id = [p['id'] for p in added['residential']['profiles']]
        pid = s.host.pid
        for key, node in [(new_id, other), (original_id, home)]:
            front_b.echo_port = node.server_address[1]
            changed = s.handle(dict(action='switch_residential', profileId=key))
            self.assertFalse(changed['error'], changed['error'])
            self.assertEqual(s.host.pid, pid)
            self.assertEqual(changed['residential']['front'], 'B')
            self.assertEqual(changed['residential']['mode'], 'global')
            previous = len(target.records)
            self.assertTrue(request('default', 'x.test', 'residence-' + node.marker))
            self.assertEqual(len(target.records), previous + 1)
            self.assertEqual(target.records[-1]['via'], node.marker)
        record('T09-C-real-paths.json', {'extra': table[45:]})
        s.disconnect()
        s.close()

if __name__ == '__main__':
    unittest.main()
