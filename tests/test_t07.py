"""T07 system proxy takeover/restore tests with injected system proxy adapter.

No test in this file touches the real Windows system proxy. The real WinINet
adapter is only reachable through tests/system_proxy_real_windows.py, which
requires an explicit opt-in and an isolated Windows test environment.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
import standalone
import system_proxy
import test_standalone as t05
import test_t06 as t06

record = t05.record
cipher = t06.cipher
yaml_doc = t06.yaml_doc
CANDIDATE = t05.CANDIDATE
CANDIDATE_SHA256 = t05.CANDIDATE_SHA256
CANDIDATE_VERSION = t05.CANDIDATE_VERSION


def confirmed_connect(session, port):
    state = session.connect(port, takeover='system')
    if state['systemProxy']['confirmRequired']:
        return session.proxy_confirm()
    return state


def snapshot(fields=None, flags=system_proxy.PROXY_TYPE_DIRECT,
             flags_present=True, restricted=False, reason=''):
    snap = system_proxy.empty_snapshot()
    snap['flags'] = {'present': flags_present, 'value': flags}
    snap['restricted'] = restricted
    snap['reason'] = reason
    for name, item in (fields or {}).items():
        if isinstance(item, dict):
            snap['fields'][name] = {'present': bool(item.get('present')),
                                    'value': item.get('value')}
        else:
            snap['fields'][name] = {'present': True, 'value': item}
    return system_proxy.normalize_snapshot(snap)


def initial_states():
    return {
        'none': snapshot(),
        'manual': snapshot({
            'proxy_enable': True,
            'proxy_server': 'user:FAKE-PROXY-CRED-9A7@10.0.0.1:8080',
            'proxy_override': '*.corp;<local>',
            'auto_config_url': {'present': False, 'value': ''},
            'auto_detect': False,
        }, flags=system_proxy.PROXY_TYPE_DIRECT | system_proxy.PROXY_TYPE_PROXY),
        'pac': snapshot({
            'proxy_enable': False,
            'proxy_server': {'present': False, 'value': ''},
            'proxy_override': {'present': False, 'value': ''},
            'auto_config_url': 'https://pac.invalid/config.pac?token=FAKE-PAC-TOKEN-8Q2',
            'auto_detect': False,
        }, flags=system_proxy.PROXY_TYPE_DIRECT | system_proxy.PROXY_TYPE_AUTO_PROXY_URL),
        'autodetect': snapshot({
            'proxy_enable': {'present': False, 'value': False},
            'proxy_server': {'present': False, 'value': ''},
            'proxy_override': {'present': False, 'value': ''},
            'auto_config_url': {'present': False, 'value': ''},
            'auto_detect': True,
        }, flags=system_proxy.PROXY_TYPE_DIRECT | system_proxy.PROXY_TYPE_AUTO_DETECT),
    }


class FakeSystemProxy:
    def __init__(self, initial, restricted=False):
        self.state = system_proxy.normalize_snapshot(copy.deepcopy(initial))
        if restricted:
            self.state['restricted'] = True
            self.state['reason'] = '检测到组织代理策略设置，未修改系统代理。'
        self.calls = []
        self.events = []
        self.write_script = []
        self.notify_script = []
        self.query_script = []
        self.unavailable = False
        # Out-of-scope sentinels: the real adapter never touches these either.
        self.sentinels = {
            'winhttp': {'ProxyEnable': 0, 'ProxyServer': '', 'hash': 'a' * 16},
            'other_users': {'sid': 'S-1-5-21-FIXTURE', 'proxy': 'direct'},
            'vpn_private': {'name': 'FixtureVPN', 'proxy': 'localhost:9999'},
            'tun': {'name': 'FixtureTUN', 'enabled': False},
        }

    def available_hint(self):
        return not self.unavailable

    def query(self):
        self.calls.append(('query',))
        self.events.append('query')
        if self.query_script:
            action = self.query_script.pop(0)
            if action == 'bad_readback':
                result = copy.deepcopy(self.state)
                result['fields']['proxy_server']['value'] = '127.0.0.1:1'
                return result
            if action in ('fail', 'deny'):
                raise system_proxy.SystemProxyFailed('无法读取当前用户系统代理设置。')
        if self.unavailable:
            result = system_proxy.empty_snapshot()
            result.update({'available': False, 'supported': False,
                           'reason': '当前系统不支持 Windows 当前用户默认 LAN 系统代理。'})
            return result
        return copy.deepcopy(self.state)

    def write(self, data):
        snapshot_data = system_proxy.normalize_snapshot(copy.deepcopy(data))
        self.calls.append(('write', snapshot_data))
        self.events.append('write')
        action = self.write_script.pop(0) if self.write_script else 'ok'
        if action == 'deny':
            raise system_proxy.SystemProxyDenied('没有权限修改当前用户系统代理设置。')
        if action in ('error', 'fail'):
            raise system_proxy.SystemProxyFailed('无法写入当前用户系统代理设置。')
        if action == 'partial':
            self.state['fields']['proxy_enable'] = {'present': True, 'value': True}
            self.state['fields']['proxy_server'] = copy.deepcopy(
                snapshot_data['fields']['proxy_server'])
            self.state['flags'] = {'present': True,
                                   'value': system_proxy.PROXY_TYPE_DIRECT}
            raise system_proxy.SystemProxyFailed('部分写入失败，回读不一致。')
        if action == 'corrupt':
            self.state = copy.deepcopy(snapshot_data)
            self.query_script.insert(0, 'bad_readback')
            return
        self.state = snapshot_data

    def notify(self):
        self.calls.append(('notify',))
        self.events.append('notify')
        action = self.notify_script.pop(0) if self.notify_script else 'ok'
        if action == 'fail':
            raise system_proxy.SystemProxyFailed('无法通知 Windows 系统代理设置已更改。')

    def writes(self):
        return [item for item in self.calls if item[0] == 'write']

    def reset_calls(self):
        self.calls = []
        self.events = []


class T07Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / 'data'
        self.yaml = self.dir / 'local.yaml'
        self.yaml.write_text(yaml_doc(0), encoding='utf-8')

    def make(self, initial=None, data=None, core=None, adapter=None):
        if adapter is None:
            adapter = FakeSystemProxy(initial or initial_states()['none'])
        if core is None:
            core = t06.T06Core()
        s = standalone.StandaloneSession(
            self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
            data_root=data or self.data, host_factory=core.host_factory,
            api_factory=core.api_factory, protector=cipher,
            fetcher=t06.NoNetworkFetcher(), system_proxy_adapter=adapter)
        self.addCleanup(s.close)
        return s, core, adapter

    def prepared(self, initial=None, data=None):
        s, core, adapter = self.make(initial, data)
        state = s.import_local(self.yaml)
        self.assertEqual(state['status'], 'imported', state.get('error'))
        return s, core, adapter

    def connected_system(self, initial=None, data=None):
        s, core, adapter = self.prepared(initial, data)
        state = s.connect(0, takeover='system')
        self.assertTrue(state['connected'], state.get('error'))
        state = s.proxy_confirm()
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertTrue(state['systemProxy']['applied'])
        return s, core, adapter


class TakeoverRestore(T07Fixture):
    def test_ui_connect_applies_once_and_restores_even_disabled_values(self):
        cases = initial_states()
        cases['saved'] = snapshot({'proxy_enable': False, 'proxy_server': '127.0.0.1:9888',
                                   'auto_config_url': 'https://disabled.invalid/proxy.pac'})
        cases['auto_only'] = snapshot({'auto_detect': True}, flags=system_proxy.PROXY_TYPE_AUTO_DETECT)
        for name, original in cases.items():
            with self.subTest(name=name):
                s, _, adapter = self.prepared(original, data=self.data/name)
                state = s.handle(dict(action='connect', takeover='system', port=0, applyIfIdle=True))
                proxy = state['systemProxy']
                if name in ('manual', 'pac'):
                    self.assertTrue(proxy['confirmRequired'])
                    self.assertFalse(adapter.writes())
                    s.proxy_cancel()
                    self.assertFalse(adapter.writes())
                else:
                    self.assertTrue(proxy['applied'], state['error'])
                    self.assertFalse(proxy['confirmRequired'])
                    self.assertEqual(len(adapter.writes()), 1)
                s.disconnect()
                self.assertTrue(system_proxy.same_exact(original, adapter.state))

    def test_ui_live_switch_and_concurrent_change(self):
        s, _, adapter = self.prepared()
        pid = s.connect(0)['pid']
        switch = dict(action='switch_takeover', takeover='system', applyIfIdle=True)
        state = s.handle(switch)
        self.assertTrue(state['systemProxy']['applied'], state['error'])
        self.assertEqual(state['pid'], pid)
        s.switch_takeover('local')
        adapter.reset_calls()
        save = s.proxy_ctl.save_record
        def change_after_save(record):
            save(record)
            adapter.state = initial_states()['pac']
        s.proxy_ctl.save_record = change_after_save
        self.assertFalse(s.handle(switch)['systemProxy']['applied'])
        self.assertFalse(adapter.writes())
        self.assertTrue(system_proxy.same_exact(adapter.state, initial_states()['pac']))

    def test_connect_protocol_cannot_skip_second_confirmation(self):
        s, _, adapter = self.prepared()
        state = s.handle({'action': 'connect', 'takeover': 'system', 'confirm': True})
        self.assertTrue(state['systemProxy']['confirmRequired'])
        self.assertFalse(adapter.writes())
        adapter.state = initial_states()['pac']
        state = s.proxy_confirm()
        self.assertTrue(state['systemProxy']['confirmRequired'])
        self.assertIn('PAC', state['systemProxy']['message'])
        self.assertFalse(adapter.writes())
        self.assertTrue(s.proxy_confirm()['systemProxy']['applied'])
        s.disconnect()
        self.assertTrue(system_proxy.same_exact(adapter.state, initial_states()['pac']))

    def test_lost_listener_refuses_takeover(self):
        s, _, adapter = self.prepared()
        s.connect(0, takeover='system')
        s.api.payload['mixed-port'] += 1
        state = s.proxy_confirm()
        self.assertFalse(state['systemProxy']['applied'])
        self.assertFalse(adapter.writes())
        self.assertFalse(s.proxy_ctl.path.exists())

    def test_external_change_during_application_and_repair_not_overwritten(self):
        s, _, adapter = self.prepared()
        external = initial_states()['pac']
        def concurrent_change():
            adapter.state = copy.deepcopy(external)
        adapter.notify = concurrent_change
        state = confirmed_connect(s, 0)
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(len(adapter.writes()), 1)
        state = s.repair_system_proxy()
        self.assertTrue(state['systemProxy']['external'])
        self.assertEqual(len(adapter.writes()), 1)
        self.assertTrue(system_proxy.same_exact(adapter.state, external))

    def test_recheck_after_journal_write(self):
        s, _, adapter = self.prepared()
        save = s.proxy_ctl.save_record
        def save_then_external(record_data):
            save(record_data)
            adapter.state = initial_states()['manual']
        s.proxy_ctl.save_record = save_then_external
        self.assertFalse(confirmed_connect(s, 0)['systemProxy']['applied'])
        self.assertFalse(adapter.writes())
        self.assertTrue(system_proxy.same_exact(adapter.state, initial_states()['manual']))

    def test_unverified_and_external_do_not_claim_applied(self):
        s, _, adapter = self.connected_system(initial_states()['none'])
        adapter.query_script = ['fail']
        s._next_proxy_check = 0
        state = s.read()['systemProxy']
        self.assertFalse(state['applied'])
        self.assertEqual(state['status'], 'unverified')
        adapter.state = initial_states()['manual']
        s._next_proxy_check = 0
        self.assertFalse(s.read()['systemProxy']['applied'])
        self.assertTrue(s.disconnect()['systemProxy']['external'])

    def test_retry_after_external_restore_reuses_core_and_restores_on_disconnect(self):
        original = initial_states()['none']
        s, _, adapter = self.connected_system(original)
        pid = s.host.pid
        adapter.state = copy.deepcopy(original)
        adapter.reset_calls()
        s._next_proxy_check = 0
        self.assertEqual(s.read()['systemProxy']['status'], 'external_detected')
        self.assertFalse(adapter.writes())
        retry = s.switch_takeover('system', apply_if_idle=True)
        self.assertTrue(retry['systemProxy']['applied'], retry['error'])
        self.assertEqual(retry['pid'], pid)
        self.assertEqual(len(adapter.writes()), 1)
        s.disconnect()
        self.assertTrue(system_proxy.same_exact(original, adapter.state))

    def test_retry_requires_confirmation_and_restores_new_external_proxy(self):
        s, _, adapter = self.connected_system(initial_states()['none'])
        external = initial_states()['pac']
        adapter.state = copy.deepcopy(external)
        adapter.reset_calls()
        s._next_proxy_check = 0
        self.assertEqual(s.read()['systemProxy']['status'], 'external_detected')
        retry = s.switch_takeover('system', apply_if_idle=True)
        self.assertTrue(retry['systemProxy']['confirmRequired'])
        self.assertFalse(adapter.writes())
        self.assertTrue(s.proxy_confirm()['systemProxy']['applied'])
        s.disconnect()
        self.assertTrue(system_proxy.same_exact(external, adapter.state))

    def test_cancel_retry_preserves_external_manual_proxy(self):
        s, _, adapter = self.connected_system(initial_states()['none'])
        external = initial_states()['manual']
        adapter.state = copy.deepcopy(external)
        adapter.reset_calls()
        s._next_proxy_check = 0
        s.read()
        self.assertTrue(s.switch_takeover('system', apply_if_idle=True)['systemProxy']['confirmRequired'])
        self.assertFalse(s.proxy_cancel()['systemProxy']['applied'])
        s.disconnect()
        self.assertFalse(adapter.writes())
        self.assertTrue(system_proxy.same_exact(external, adapter.state))

    def test_retry_after_unverified_read_does_not_cycle_or_lose_original(self):
        original = initial_states()['manual']
        s, _, adapter = self.connected_system(original)
        adapter.reset_calls()
        adapter.query_script = ['fail', 'fail']
        s._next_proxy_check = 0
        self.assertEqual(s.read()['systemProxy']['status'], 'unverified')
        self.assertEqual(s.switch_takeover('system')['systemProxy']['status'], 'unverified')
        self.assertTrue(s.switch_takeover('system')['systemProxy']['applied'])
        self.assertFalse(adapter.writes())
        s.disconnect()
        self.assertTrue(system_proxy.same_exact(original, adapter.state))

    def test_policy_change_after_takeover_prevents_restore_write(self):
        s, _, adapter = self.connected_system(initial_states()['manual'])
        adapter.state['restricted'] = True
        adapter.reset_calls()
        state = s.disconnect()
        self.assertTrue(state['connected'])
        self.assertTrue(state['systemProxy']['repairRequired'])
        self.assertFalse(adapter.writes())
        adapter.state['restricted'] = False
        self.assertFalse(s.disconnect()['connected'])

    def test_closed_recovery_preview_does_not_write(self):
        s, _, adapter = self.connected_system(initial_states()['pac'])
        other, _, _ = self.make(adapter=adapter)
        adapter.reset_calls()
        self.assertTrue(other.state()['systemProxy']['repairRequired'])
        other.close()
        self.assertEqual(adapter.calls, [])
        self.assertTrue(s.proxy_ctl.path.exists())
        s.disconnect()

    def test_corrupt_recovery_record_cannot_erase_missing_fields(self):
        s, _, adapter = self.connected_system(initial_states()['manual'])
        bad = s.proxy_ctl.load_record()
        del bad['original']['fields']['auto_detect']
        s.proxy_ctl.save_record(bad)
        other, _, _ = self.make(adapter=adapter)
        adapter.reset_calls()
        self.assertEqual(other.repair_system_proxy()['systemProxy']['status'], 'record_error')
        other.close()
        self.assertFalse(adapter.writes())

    def test_oversized_original_and_encryption_failure_are_not_lossy(self):
        s, _, adapter = self.prepared()
        adapter.state['fields']['proxy_override'] = {'present': True, 'value': 'a'*4100}
        self.assertFalse(confirmed_connect(s, 0)['connected'])
        adapter.state = initial_states()['none']
        def encryption_failure(*args):
            raise ValueError('FAKE-SECRET')
        s.proxy_ctl.protector = encryption_failure
        result = confirmed_connect(s, 0)
        self.assertFalse(result['connected'])
        self.assertNotIn('FAKE-SECRET', str(result))
        self.assertFalse(adapter.writes())

    def test_external_bypass_still_points_here_does_not_stop_listener(self):
        s, _, adapter = self.connected_system(initial_states()['none'])
        adapter.state['fields']['proxy_override']['value'] = '*.external'
        adapter.reset_calls()
        self.assertTrue(s.disconnect()['connected'])
        self.assertTrue(s.host.running)
        adapter.state = initial_states()['manual']
        self.assertFalse(s.disconnect()['connected'])
        self.assertFalse(adapter.writes())

    def test_t07_a_four_initial_states_confirm_apply_restore(self):
        expected_kinds = {
            'none': ['none'], 'manual': ['manual'],
            'pac': ['pac'], 'autodetect': ['autodetect'],
        }
        for label, initial in initial_states().items():
            with self.subTest(initial=label):
                data = self.data / label
                s, core, adapter = self.prepared(initial, data=data)
                state = s.connect(0, takeover='system')
                self.assertTrue(state['connected'], state.get('error'))
                proxy = state['systemProxy']
                self.assertTrue(proxy['confirmRequired'])
                self.assertFalse(proxy['applied'])
                self.assertEqual(proxy['takeover'], 'local')
                self.assertEqual([c for c in adapter.calls if c[0] in ('write', 'notify')], [])
                self.assertTrue(system_proxy.same_exact(adapter.state, initial))
                rendered = json.dumps(state, ensure_ascii=False)
                self.assertNotIn('FAKE-PROXY-CRED', rendered)
                self.assertNotIn('FAKE-PAC-TOKEN', rendered)
                self.assertIn('确认', proxy['message'])
                self.assertIn('取消', proxy['message'])
                state = s.proxy_confirm()
                self.assertEqual(state['error'], '', state.get('error'))
                proxy = state['systemProxy']
                self.assertTrue(proxy['applied'])
                self.assertFalse(proxy['confirmRequired'])
                self.assertEqual(proxy['takeover'], 'system')
                self.assertEqual(proxy['status'], 'applied')
                port = state['port']
                active = adapter.state
                self.assertEqual(active['fields']['proxy_enable']['value'], True)
                self.assertEqual(active['fields']['proxy_server']['value'],
                                 '127.0.0.1:{}'.format(port))
                override = active['fields']['proxy_override']['value']
                for token in ('<local>', 'localhost', '127.0.0.1'):
                    self.assertIn(token, override)
                if label == 'manual':
                    self.assertIn('*.corp', override)
                self.assertEqual(active['fields']['auto_config_url']['value'], '')
                self.assertFalse(active['fields']['auto_detect']['value'])
                self.assertEqual(active['flags']['value'], 3)
                # Ordered write -> notify -> readback.
                events = list(adapter.events)
                self.assertIn('write', events)
                self.assertLess(events.index('write'), events.index('notify'))
                self.assertEqual(events[-1], 'query')
                self.assertGreater(len(events) - 1, events.index('notify'))
                # Simulated test application follows the system proxy value.
                client_proxy = adapter.state['fields']['proxy_server']['value']
                self.assertEqual(client_proxy, '127.0.0.1:{}'.format(port))
                self.assertTrue(adapter.state['fields']['proxy_enable']['value'])
                # Recovery record is DPAPI/encrypted and holds the exact original.
                record_data = s.proxy_ctl.load_record()
                self.assertEqual(record_data['phase'], 'active')
                self.assertTrue(system_proxy.same_exact(
                    record_data['original'], initial))
                self.assertTrue(system_proxy.same_exact(
                    record_data['planned'], active))
                raw_record = (data / 'system_proxy.bin').read_bytes()
                self.assertNotIn(b'FAKE-PROXY-CRED', raw_record)
                self.assertNotIn(b'FAKE-PAC-TOKEN', raw_record)
                state = s.disconnect()
                self.assertFalse(state['connected'])
                self.assertEqual(state['error'], '')
                self.assertEqual(state['systemProxy']['status'], 'restored')
                self.assertFalse(state['systemProxy']['applied'])
                self.assertFalse(state['systemProxy']['repairRequired'])
                self.assertTrue(system_proxy.same_exact(adapter.state, initial))
                self.assertIsNone(s.proxy_ctl.load_record())
                self.assertFalse((data / 'system_proxy.bin').exists())
                record('T07-A-state-{}.json'.format(label), {
                    'initial_kinds': expected_kinds[label],
                    'initial_redacted': system_proxy.safe_summary(initial),
                    'confirmation_required_before_write': True,
                    'applied_server_matches_core_port': True,
                    'write_notify_readback_order': True,
                    'restored_exact': True,
                    'restored_redacted': system_proxy.safe_summary(adapter.state),
                    'record_cleared': True,
                    'client_proxy_matched_core_port': True,
                    'raw_credentials_in_state_or_record': 0})
                s.close()

    def test_t07_b_external_modification_is_preserved(self):
        s, core, adapter = self.connected_system(initial_states()['manual'])
        external = snapshot({
            'proxy_enable': True,
            'proxy_server': '203.0.113.9:3128',
            'proxy_override': '*.external',
            'auto_config_url': {'present': False, 'value': ''},
            'auto_detect': False,
        }, flags=3)
        adapter.state = copy.deepcopy(external)
        s._next_proxy_check = 0.0
        state = s.read()
        self.assertTrue(state['systemProxy']['external'])
        self.assertEqual(state['systemProxy']['status'], 'external_detected')
        self.assertIn('外部', state['systemProxy']['message'])
        adapter.reset_calls()
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        self.assertEqual(state['systemProxy']['status'], 'external')
        self.assertFalse(state['systemProxy']['repairRequired'])
        self.assertTrue(system_proxy.same_exact(adapter.state, external))
        self.assertEqual(adapter.writes(), [])
        record_data = s.proxy_ctl.load_record()
        self.assertEqual(record_data['phase'], 'external_preserved')
        self.assertTrue(system_proxy.same_exact(record_data['actual'], external))
        adapter.reset_calls()
        state = s.repair_system_proxy()
        self.assertEqual(state['systemProxy']['status'], 'external')
        self.assertTrue(system_proxy.same_exact(adapter.state, external))
        self.assertEqual(adapter.writes(), [])
        record('T07-B-external.json', {
            'external_detected_on_read': True,
            'external_value_preserved': True,
            'restore_writes': 0,
            'record_phase': 'external_preserved'})
        s.close()

    def test_t07_b_cancel_before_write_changes_nothing(self):
        initial = initial_states()['manual']
        s, core, adapter = self.prepared(initial)
        state = s.connect(0, takeover='system')
        self.assertTrue(state['connected'])
        self.assertTrue(state['systemProxy']['confirmRequired'])
        self.assertEqual(adapter.writes(), [])
        state = s.proxy_cancel()
        self.assertEqual(state['error'], '')
        self.assertFalse(state['systemProxy']['confirmRequired'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(state['systemProxy']['status'], 'cancelled')
        self.assertEqual(state['systemProxy']['takeover'], 'local')
        self.assertTrue(state['connected'])
        self.assertEqual(adapter.writes(), [])
        self.assertEqual([c for c in adapter.calls if c[0] == 'notify'], [])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        adapter.reset_calls()
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(adapter.writes(), [])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        record('T07-B-cancel.json', {
            'confirm_required': True, 'writes_after_cancel': 0,
            'original_unchanged': True, 'connected_local_after_cancel': True})
        s.close()

    def test_t07_b_policy_restriction_denies_without_writing(self):
        initial = initial_states()['none']
        adapter = FakeSystemProxy(initial, restricted=True)
        s, core, adapter = self.make(adapter=adapter)
        s.import_local(self.yaml)
        state = confirmed_connect(s, 0)
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('组织', state['error'])
        self.assertEqual(state['systemProxy']['status'], 'restricted')
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(adapter.writes(), [])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertEqual(len(core.hosts), 1)
        self.assertTrue(core.hosts[-1].stop_calls >= 1)
        record('T07-B-restricted.json', {
            'denied_by_policy': True, 'writes': 0,
            'core_stopped': True, 'applied': False})
        s.close()

    def test_t07_b_permission_denied_is_not_reported_as_applied(self):
        initial = initial_states()['none']
        adapter = FakeSystemProxy(initial)
        adapter.write_script = ['deny']
        s, core, adapter = self.make(adapter=adapter)
        s.import_local(self.yaml)
        state = confirmed_connect(s, 0)
        self.assertFalse(state['connected'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(state['systemProxy']['status'], 'failed')
        self.assertIn('权限', state['error'])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertIsNone(s.proxy_ctl.load_record())
        self.assertEqual(core.hosts[-1].stop_calls, 1)
        record('T07-B-permission-denied.json', {
            'error_mentions_permission': True, 'applied': False,
            'original_unchanged': True, 'record_cleared': True})
        s.close()

    def test_t07_b_port_failure_never_touches_system_proxy(self):
        port = t05.free_port()
        core = t06.T06Core(occupied={port})
        adapter = FakeSystemProxy(initial_states()['none'])
        s, core, adapter = self.make(core=core, adapter=adapter)
        s.import_local(self.yaml)
        state = confirmed_connect(s, port)
        self.assertFalse(state['connected'])
        self.assertIn('占用', state['error'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(adapter.calls, [])
        self.assertEqual(adapter.writes(), [])
        record('T07-B-port-failure.json', {
            'core_port_failure': True, 'adapter_calls': 0,
            'adapter_writes': 0, 'applied': False})
        s.close()

    def test_t07_b_partial_write_rolls_back_or_keeps_repair(self):
        initial = initial_states()['manual']
        # Partial write followed by successful restore.
        adapter = FakeSystemProxy(initial)
        adapter.write_script = ['partial', 'ok']
        s, core, adapter = self.make(adapter=adapter)
        s.import_local(self.yaml)
        state = confirmed_connect(s, 0)
        self.assertFalse(state['connected'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertIn('部分写入失败', state['error'])
        self.assertIn('已恢复', state['systemProxy']['message'])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertIsNone(s.proxy_ctl.load_record())
        self.assertEqual(core.hosts[-1].stop_calls, 1)
        self.assertEqual(len(adapter.writes()), 2)
        s.close()

        # Partial write and restore failure -> record retained, repair works.
        data2 = self.data / 'partial-fail'
        adapter2 = FakeSystemProxy(initial)
        adapter2.write_script = ['partial', 'error']
        s2, core2, adapter2 = self.make(data=data2, adapter=adapter2)
        s2.import_local(self.yaml)
        state = confirmed_connect(s2, 0)
        self.assertFalse(state['connected'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertTrue(state['systemProxy']['repairRequired'])
        self.assertEqual(state['systemProxy']['status'], 'repair_required')
        record_data = s2.proxy_ctl.load_record()
        self.assertEqual(record_data['phase'], 'failed')
        self.assertFalse(system_proxy.same_exact(adapter2.state, initial))
        hosts_before = len(core2.hosts)
        state = s2.connect(0, takeover='local')
        self.assertEqual(len(core2.hosts), hosts_before)
        self.assertIn('修复', state['error'])
        adapter2.write_script = []
        state = s2.repair_system_proxy()
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse(state['systemProxy']['repairRequired'])
        self.assertEqual(state['systemProxy']['status'], 'restored')
        self.assertTrue(system_proxy.same_exact(adapter2.state, initial))
        self.assertIsNone(s2.proxy_ctl.load_record())
        record('T07-B-partial-write.json', {
            'partial_detected': True,
            'partial_then_restore_ok': True,
            'restore_failure_kept_record': True,
            'repair_restored_original': True,
            'repair_cleared_record': True,
            'connect_blocked_while_repair_required': True})
        s2.close()

    def test_t07_b_readback_mismatch_and_notify_failure_roll_back(self):
        initial = initial_states()['none']
        for label, script, notify_script, phrase in (
                ('corrupt', ['corrupt'], [], '读回不一致'),
                ('notify', [], ['fail'], '通知')):
            with self.subTest(kind=label):
                adapter = FakeSystemProxy(initial)
                adapter.write_script = list(script)
                adapter.notify_script = list(notify_script)
                s, core, adapter = self.make(adapter=adapter,
                                             data=self.data / label)
                s.import_local(self.yaml)
                state = confirmed_connect(s, 0)
                self.assertFalse(state['connected'])
                self.assertFalse(state['systemProxy']['applied'])
                self.assertIn(phrase, state['systemProxy']['message'])
                self.assertIn('已恢复', state['systemProxy']['message'])
                self.assertTrue(system_proxy.same_exact(adapter.state, initial))
                self.assertIsNone(s.proxy_ctl.load_record())
                record('T07-B-{}.json'.format(label), {
                    'failure': label, 'applied': False,
                    'rollback_exact': True, 'record_cleared': True})
                s.close()

    def test_t07_b_restore_failure_keeps_core_and_repair_then_disconnect(self):
        initial = initial_states()['manual']
        s, core, adapter = self.connected_system(initial)
        host = s.host
        planned = copy.deepcopy(adapter.state)
        adapter.write_script = ['error']
        state = s.disconnect()
        self.assertTrue(state['connected'])
        self.assertEqual(state['status'], 'connected')
        self.assertIn('恢复失败', state['error'])
        self.assertTrue(state['systemProxy']['repairRequired'])
        self.assertEqual(state['systemProxy']['status'], 'repair_required')
        self.assertFalse(state['systemProxy']['applied'])
        self.assertIs(s.host, host)
        self.assertEqual(host.stop_calls, 0)
        self.assertTrue(system_proxy.same_exact(adapter.state, planned))
        record_data = s.proxy_ctl.load_record()
        self.assertEqual(record_data['phase'], 'failed')
        # Repair restores original without stopping core; then disconnect works.
        adapter.write_script = []
        state = s.repair_system_proxy()
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse(state['systemProxy']['repairRequired'])
        self.assertEqual(state['systemProxy']['status'], 'restored')
        self.assertTrue(state['connected'])
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertIsNone(s.proxy_ctl.load_record())
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertEqual(state['error'], '')
        self.assertGreaterEqual(host.stop_calls, 1)
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        record('T07-B-restore-failure.json', {
            'core_kept_running_on_restore_failure': True,
            'repair_required_shown': True,
            'restore_record_kept': True,
            'repair_restored_original': True,
            'disconnect_after_repair_clean': True})
        s.close()

    def test_t07_b_core_crash_restores_system_proxy_or_requires_repair(self):
        initial = initial_states()['manual']
        s, core, adapter = self.connected_system(initial)
        s.host.crash(9)
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertIn('退出码 9', state['error'])
        self.assertIn('系统代理已恢复', state['error'])
        self.assertEqual(state['systemProxy']['status'], 'restored')
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertIsNone(s.proxy_ctl.load_record())
        s.close()

        s2, core2, adapter2 = self.connected_system(initial, data=self.data / 'crashfail')
        planned = copy.deepcopy(adapter2.state)
        adapter2.write_script = ['error']
        s2.host.crash(9)
        state = s2.read()
        self.assertFalse(state['connected'])
        self.assertTrue(state['systemProxy']['repairRequired'])
        self.assertIn('修复系统代理', state['error'])
        self.assertTrue(system_proxy.same_exact(adapter2.state, planned))
        self.assertIsNotNone(s2.proxy_ctl.load_record())
        record('T07-B-core-crash.json', {
            'crash_restored_exact': True,
            'restore_failure_kept_record_and_repair': True})
        s2.close()

    def test_t07_b_close_restores_system_proxy_before_stopping_core(self):
        initial = initial_states()['manual']
        s, core, adapter = self.connected_system(initial)
        host = s.host
        events = []
        original_notify = adapter.notify
        original_stop = host.stop

        def notify():
            events.append('notify')
            return original_notify()

        def stop():
            events.append('host_stop')
            return original_stop()

        adapter.notify = notify
        host.stop = stop
        s.close()
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertIsNone(s.proxy_ctl.load_record())
        self.assertGreaterEqual(host.stop_calls, 1)
        self.assertIn('notify', events)
        self.assertIn('host_stop', events)
        self.assertLess(events.index('notify'), events.index('host_stop'))
        self.assertIsNone(s.host)
        record('T07-B-close-order.json', {
            'restore_notified_before_core_stop': True,
            'restored_exact': True, 'record_cleared': True})

    def test_t07_b_restore_query_failure_and_boot_repair_record(self):
        initial = initial_states()['manual']
        s, core, adapter = self.connected_system(initial)
        planned = copy.deepcopy(adapter.state)
        adapter.query_script = ['fail']
        state = s.disconnect()
        self.assertTrue(state['connected'])
        self.assertTrue(state['systemProxy']['repairRequired'])
        self.assertIn('无法确认', state['error'])
        self.assertIsNotNone(s.host)
        self.assertTrue(system_proxy.same_exact(adapter.state, planned))
        # Simulate abrupt process loss: close attempts restore but fails too.
        adapter.write_script = ['error']
        s.close()
        self.assertTrue(system_proxy.same_exact(adapter.state, planned))
        self.assertIsNotNone(s.proxy_ctl.load_record())
        # Restart on the same encrypted data: repair is required and connect
        # is blocked until the repair entry restores the original.
        data_bytes = (self.data / 'system_proxy.bin').read_bytes()
        self.assertNotIn(b'FAKE-PROXY-CRED', data_bytes)
        adapter2 = FakeSystemProxy(planned)
        s2, core2, adapter2 = self.make(data=self.data, adapter=adapter2)
        boot = s2.read()
        self.assertTrue(boot['systemProxy']['repairRequired'])
        self.assertEqual(boot['systemProxy']['status'], 'repair_required')
        s2.import_local(self.yaml)
        state = s2.connect(0, takeover='local')
        self.assertFalse(state['connected'])
        self.assertIn('修复', state['error'])
        state = s2.repair_system_proxy()
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse(state['systemProxy']['repairRequired'])
        self.assertTrue(system_proxy.same_exact(adapter2.state, initial))
        self.assertIsNone(s2.proxy_ctl.load_record())
        state = s2.connect(0, takeover='local')
        self.assertTrue(state['connected'], state.get('error'))
        s2.disconnect()
        record('T07-B-boot-repair.json', {
            'abrupt_record_persisted_encrypted': True,
            'boot_repair_required': True,
            'connect_blocked_until_repair': True,
            'repair_restored_original': True,
            'connect_after_repair': True})
        s2.close()

    def test_t07_b_external_change_while_repair_record_preserved(self):
        initial = initial_states()['manual']
        s, core, adapter = self.connected_system(initial)
        adapter.write_script = ['error']
        state = s.disconnect()
        self.assertTrue(state['systemProxy']['repairRequired'])
        external = snapshot({
            'proxy_enable': True, 'proxy_server': '198.51.100.4:8080',
            'proxy_override': {'present': False, 'value': ''},
            'auto_config_url': {'present': False, 'value': ''},
            'auto_detect': False,
        }, flags=3)
        adapter.state = copy.deepcopy(external)
        state = s.repair_system_proxy()
        self.assertEqual(state['error'], '')
        self.assertEqual(state['systemProxy']['status'], 'external')
        self.assertFalse(state['systemProxy']['repairRequired'])
        self.assertTrue(system_proxy.same_exact(adapter.state, external))
        record('T07-B-repair-external-preserve.json', {
            'external_change_during_failed_restore_preserved': True})
        s.close()


class Isolation(T07Fixture):
    @unittest.skipUnless(os.name == 'nt', 'WinINet ABI')
    def test_zero_flags_rejected_before_snapshot(self):
        adapter = object.__new__(system_proxy.WinInetSystemProxy)
        original = initial_states()['autodetect']
        adapter._read_registry = lambda: original['fields']
        adapter._policy_restriction = lambda: ''
        adapter._query_flags = lambda option: 0
        with self.assertRaisesRegex(system_proxy.SystemProxyFailed, '标志为 0'):
            adapter.query()
        adapter._query_flags = lambda option: None if option == 10 else 9
        self.assertTrue(system_proxy.same_exact(original, adapter.query()))
        adapter._query_flags = lambda option: None if option == 10 else 0
        with self.assertRaises(system_proxy.SystemProxyFailed):
            adapter.query()
        adapter._query_flags = lambda option: 9 if option == 10 else 1
        self.assertEqual(adapter.query()['flags']['value'], 9)

    @unittest.skipUnless(os.name == 'nt', 'WinINet ABI')
    def test_wininet_option_layout_and_refresh_failure_without_os_writes(self):
        import ctypes as ct
        calls = []

        class Stub:
            def InternetSetOptionW(self, handle, option, ptr, length):
                calls.append(option)
                if ptr:
                    layout = system_proxy._PerConnOptionList
                    opts = ct.cast(ptr, ct.POINTER(layout)).contents
                    self.options = (length, opts.dwSize, opts.pszConnection,
                                    [opts.pOptions[i].dwOption for i in range(opts.dwOptionCount)],
                                    opts.pOptions[0].value.dwValue,
                                    [opts.pOptions[i].value.pszValue for i in range(1, 4)])
                return option != system_proxy._INTERNET_OPTION_REFRESH

        adapter = object.__new__(system_proxy.WinInetSystemProxy)
        adapter._policy_restriction = lambda: ''
        writes = []
        adapter._sync_registry = writes.append
        adapter.wininet = Stub()
        initial = initial_states()['pac']
        adapter.write(initial)
        size = ct.sizeof(system_proxy._PerConnOptionList)
        self.assertEqual(adapter.wininet.options,
                         (size, size, None, [1, 2, 3, 4], 5,
                          [None, None, initial['fields']['auto_config_url']['value']]))
        self.assertEqual(writes, [initial])
        with self.assertRaises(system_proxy.SystemProxyFailed):
            adapter.notify()
        self.assertEqual(calls, [75, 39, 37])

    def test_t07_c_ten_rounds_keep_original_snapshot(self):
        initial = initial_states()['manual']
        s, core, adapter = self.prepared(initial)
        original_hash = hashlib.sha256(json.dumps(
            initial, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        rounds = []
        for index in range(10):
            state = confirmed_connect(s, 0)
            self.assertTrue(state['connected'], state.get('error'))
            self.assertEqual(state['error'], '', state.get('error'))
            self.assertTrue(state['systemProxy']['applied'])
            port = state['port']
            self.assertEqual(adapter.state['fields']['proxy_server']['value'],
                             '127.0.0.1:{}'.format(port))
            record_data = s.proxy_ctl.load_record()
            self.assertTrue(system_proxy.same_exact(
                record_data['original'], initial))
            state = s.disconnect()
            self.assertFalse(state['connected'])
            self.assertEqual(state['error'], '')
            self.assertTrue(system_proxy.same_exact(adapter.state, initial))
            self.assertIsNone(s.proxy_ctl.load_record())
            rounds.append({'round': index + 1, 'port': port,
                           'original_preserved': True,
                           'restored_exact': True})
        self.assertEqual(len(rounds), 10)
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        sentinels_hash = hashlib.sha256(json.dumps(
            adapter.sentinels, sort_keys=True).encode('utf-8')).hexdigest()
        self.assertEqual(adapter.sentinels['winhttp']['hash'], 'a' * 16)
        record('T07-C-repeat10.json', {
            'rounds': 10, 'original_snapshot_sha256': original_hash,
            'all_rounds_original_preserved': True,
            'final_exact_restore': True,
            'out_of_scope_sentinels_unchanged': True,
            'sentinels_sha256': sentinels_hash,
            'round_details': rounds,
            'final_redacted': system_proxy.safe_summary(adapter.state)})
        s.close()

    def test_t07_c_state_and_encrypted_record_redaction(self):
        initial = initial_states()['manual']
        # Also make the PAC URL present so both secrets are in the original.
        initial['fields']['auto_config_url'] = {
            'present': True, 'value': 'https://pac.invalid/config.pac?token=FAKE-PAC-TOKEN-8Q2'}
        initial['flags'] = {'present': True, 'value': 3}
        s, core, adapter = self.prepared(initial)
        state = s.connect(0, takeover='system')
        token_values = ['FAKE-PROXY-CRED-9A7', 'FAKE-PAC-TOKEN-8Q2']
        self.assertNotIn('FAKE-PROXY-CRED', json.dumps(state, ensure_ascii=False))
        self.assertNotIn('FAKE-PAC-TOKEN', json.dumps(state, ensure_ascii=False))
        state = s.proxy_confirm()
        self.assertEqual(state['error'], '', state.get('error'))
        rendered = json.dumps(state, ensure_ascii=False)
        for token in token_values:
            self.assertNotIn(token, rendered)
        # Scan every ordinary/encrypted file while active.
        scanned = 0
        for path in self.data.rglob('*'):
            if path.is_file():
                raw = path.read_bytes()
                scanned += 1
                for token in token_values:
                    self.assertNotIn(token.encode('utf-8'), raw)
        record_bytes = (self.data / 'system_proxy.bin').read_bytes()
        for token in token_values:
            self.assertNotIn(token.encode('utf-8'), record_bytes)
        state = s.disconnect()
        self.assertEqual(state['error'], '')
        for token in token_values:
            self.assertNotIn(token, json.dumps(state, ensure_ascii=False))
        record('T07-C-redaction.json', {
            'files_scanned': scanned,
            'state_leaks': 0, 'record_file_leaks': 0,
            'errors_leaks': 0})
        s.close()


class T07Protocol(T07Fixture):
    def test_protocol_confirm_cancel_and_default_local(self):
        initial = initial_states()['manual']
        s, core, adapter = self.prepared(initial)
        # Default connect command stays local-only and never queries/writes.
        out = t05.standalone.run_protocol if hasattr(t05.standalone, 'run_protocol') else None
        state = s.handle({'action': 'disconnect'})
        adapter.reset_calls()
        state = s.handle({'action': 'connect', 'port': 0})
        self.assertTrue(state['connected'])
        self.assertEqual(state['systemProxy']['status'], 'idle')
        self.assertEqual(adapter.calls, [])
        state = s.handle({'action': 'disconnect'})
        self.assertFalse(state['connected'])
        self.assertEqual(adapter.writes(), [])
        state = s.handle({'action': 'connect', 'port': 0, 'takeover': 'system'})
        self.assertTrue(state['systemProxy']['confirmRequired'])
        self.assertEqual(adapter.writes(), [])
        state = s.handle({'action': 'proxy_confirm'})
        self.assertTrue(state['systemProxy']['applied'])
        self.assertEqual(state['error'], '')
        state = s.handle({'action': 'disconnect'})
        self.assertEqual(state['systemProxy']['status'], 'restored')
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        record('T07-protocol.json', {
            'default_local_no_adapter_calls': True,
            'confirm_action_applied': True,
            'disconnect_restored': True})
        s.close()


@unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(),
                     'real Mihomo core requires Windows and local candidate')
class RealCoreT07(t05.RealCoreFixture):
    def test_isolated_runner_fake_settings_real_core(self):
        from types import SimpleNamespace
        import system_proxy_real_windows as runner
        self.assertEqual(runner.main([]), 2)
        initial = initial_states()['manual']
        adapter = FakeSystemProxy(initial)
        s = standalone.StandaloneSession(CANDIDATE, data_root=self.data,
                                         system_proxy_adapter=adapter)
        self.addCleanup(s.close)
        self.data.mkdir(exist_ok=True)
        args = SimpleNamespace(rounds=10, port=0, hold_seconds=0, expect_external=False)
        report = {'cycles': [], 'adapter': 'fake', 'client': 'explicit-loopback'}

        def client(path, port):
            self.assertTrue(system_proxy.same_exact(s.proxy_ctl.load_record()['original'], initial))
            self.assertNotIn(b'FAKE-PROXY-CRED', s.proxy_ctl.path.read_bytes())
            self.assertEqual(adapter.state['fields']['proxy_server']['value'],
                             '127.0.0.1:%s' % port)
            with socket.create_connection(('127.0.0.1', port), timeout=5) as sock:
                sock.sendall(b'GET http://rh-check.invalid' + path +
                             b' HTTP/1.1\r\nHost: rh-check.invalid\r\nConnection: close\r\n\r\n')
                with sock.makefile('rb') as stream:
                    return stream.read(4096).endswith(b'via=A')

        runner.exercise(s, self.data, args, report, client)
        self.assertEqual(len(report['cycles']), 10)
        self.assertTrue(system_proxy.same_exact(adapter.state, initial))
        self.assertFalse(s.proxy_ctl.path.exists())
        record('T07-C-fake-real-core.json', report)

        changed = initial_states()['autodetect']
        def external_client(path, port):
            ok = client(path, port)
            adapter.state = copy.deepcopy(changed)
            adapter.reset_calls()
            return ok

        args.rounds = 1
        args.expect_external = True
        external = {'cycles': [], 'adapter': 'fake', 'client': 'explicit-loopback'}
        runner.exercise(s, self.data, args, external, external_client)
        self.assertTrue(system_proxy.same_exact(adapter.state, changed))
        self.assertEqual(adapter.writes(), [])
        record('T07-B-fake-real-core.json', external)

    def test_real_core_through_fake_system_proxy_settings(self):
        target = t05.StaticServer(t05.TargetHandler)
        front = t05.StaticServer(t06.T06ForwardHandler, marker='A',
                                 target_port=target.server_address[1])
        front.echo_port = None
        # T06ForwardHandler routes the loopback target; the request hostname
        # is a dotted domain so it is not bypassed by <local>/localhost rules.
        for server in (target, front):
            t05.start_server(server)
            self.addCleanup(server.close)
        target_port = target.server_address[1]
        front_port = front.server_address[1]
        doc = yaml_doc(0, rules=['MATCH,手动组']).replace(
            'port: 39002', 'port: %d' % front_port).replace(
            'port: 39003', 'port: %d' % front_port).replace(
                ':39050/delay', ':%d/delay' % target_port)
        path = self.dir / 'real.yaml'
        path.write_text(doc, encoding='utf-8')
        adapter = FakeSystemProxy(initial_states()['none'])
        core = t06.T06Core()
        s = standalone.StandaloneSession(
            CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
            data_root=self.data, system_proxy_adapter=adapter,
            fetcher=t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        self.assertEqual(s.import_local(str(path))['status'], 'imported')
        state = confirmed_connect(s, 0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertTrue(state['systemProxy']['applied'])
        core_port = state['port']
        # Simulated system-proxy-following client reads the adapter snapshot.
        settings = adapter.state['fields']
        self.assertTrue(settings['proxy_enable']['value'])
        self.assertEqual(settings['proxy_server']['value'],
                         '127.0.0.1:{}'.format(core_port))
        bypass = settings['proxy_override']['value'].lower()
        self.assertNotIn('target.test', bypass)
        host, port_text = settings['proxy_server']['value'].rsplit(':', 1)
        request = ('GET http://target.test:{}/probe?id=sysproxy HTTP/1.1\r\n'
                   'Host: target.test:{}\r\nConnection: close\r\n\r\n').format(
                       target_port, target_port).encode('ascii')
        with socket.create_connection((host, int(port_text)), timeout=5) as sock:
            sock.settimeout(5)
            sock.sendall(request)
            data = b''
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        self.assertIn(b'via=A', data)
        found = [r for r in target.records
                 if r['path'] == '/probe?id=sysproxy' and r['via'] == 'A']
        self.assertTrue(found)
        state = s.disconnect()
        self.assertEqual(state['systemProxy']['status'], 'restored')
        self.assertTrue(system_proxy.same_exact(
            adapter.state, initial_states()['none']))
        record('T07-A-real-core-client.json', {
            'client_followed_injected_system_proxy': True,
            'target_record_via': 'A', 'core_port': core_port,
            'restored_exact': True})
        s.close()


if __name__ == '__main__':
    unittest.main()
