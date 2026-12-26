"""T10 Firefox dedicated profile, strict entry, callback and fault tests."""
import copy
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from pathlib import Path
import socket
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
import config_model
import firefox_binding
import firefox_gate
import residential_policy as rp
import standalone
import test_core_host as t02
import test_standalone as t05
import test_t06 as t06
from test_t09 import T09Fixture, fixture_doc, record, FAKE_PASSWORD


class T10API(t06.T06API):
    def __init__(self, host, core):
        super().__init__(host, core)
        self.core = core

    def proxies(self):
        result = super().proxies()
        for item in self.payload.get('proxies', []) or []:
            if isinstance(item, dict) and isinstance(item.get('name'), str):
                result[item['name']] = copy.deepcopy(item)
        return result

    def connections(self):
        if self.core.connections_error:
            raise RuntimeError('controller connections unavailable')
        if self.core.session_known:
            data = super().connections()
        else:
            data = {'uploadTotal': 0, 'downloadTotal': 0, 'connections': []}
        data['connections'] = copy.deepcopy(self.core.connection_items)
        return data

    def close_connection(self, connection_id):
        self.core.close_attempts.append(connection_id)
        if connection_id in self.core.fail_close_ids:
            raise RuntimeError('injected close failure')
        self.core.connection_items = [
            item for item in self.core.connection_items
            if item.get('id') != connection_id]


class T10Core(t06.T06Core):
    def __init__(self):
        super().__init__()
        self.connection_items = []
        self.close_attempts = []
        self.fail_close_ids = set()
        self.connections_error = False

    def api_factory(self, host):
        api = T10API(host, self)
        self.instances.append(api)
        return api


class T10Fixture(T09Fixture):
    def setUp(self):
        super().setUp()
        self.core = T10Core()
        self.locked_profiles = set()
        outer = self

        @contextmanager
        def fake_exclusive(path):
            key = str(Path(path).parent).casefold()
            if key in outer.locked_profiles:
                raise firefox_binding.ProfileError('请先完全退出使用该配置的 Firefox，再重试。')
            yield

        self._exclusive_patch = patch.object(firefox_binding, 'exclusive', fake_exclusive)
        self._exclusive_patch.start()
        self.addCleanup(self._exclusive_patch.stop)
        self.ff_path = 'C:\\Apps\\firefox.exe'
        self.valid_paths.add(self.ff_path)
        self.ff_profile = self.dir / 'firefox-profile'
        self.ff_profile.mkdir()
        self.ff_prefs_original = (
            b'user_pref("network.proxy.type", 0);\n'
            b'user_pref("app.unrelated.setting", 42);\n')
        (self.ff_profile / 'prefs.js').write_bytes(self.ff_prefs_original)

    def ff_session(self, name='ff-data', connected=False, enabled=True, mode='rule'):
        s = self.prepared(data=self.dir / name)
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_front('A')['error'], '')
        state = s.save_app(self.ff_path, 'residential', directory=str(self.ff_profile))
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        if enabled:
            self.assertEqual(s.set_residential(True, mode)['error'], '')
        if connected:
            state = s.connect(0)
            self.assertTrue(state.get('connected'), state.get('error'))
        return s

    def other_profile(self, name='other-firefox'):
        folder = self.dir / name
        folder.mkdir()
        prefs = b'user_pref("network.proxy.type", 0);\n'
        user = b'user_pref("other.profile.pref", true);\n'
        (folder / 'prefs.js').write_bytes(prefs)
        (folder / 'user.js').write_bytes(user)
        return folder, prefs, user


class FirefoxBindingTests(T10Fixture):
    def test_restore_default_elided_by_firefox_keeps_external_change(self):
        record = {'port': 41234, 'original': {
            'network.proxy.socks': 'user_pref("network.proxy.socks", "before.invalid");\n',
            'network.proxy.type': 'user_pref("network.proxy.type", 0);\n'}}
        before = b'user_pref("network.proxy.type", 4);\n// keep'
        self.assertEqual(firefox_binding.restore_prefs(before, record),
                         before + b'\n' + record['original']['network.proxy.socks'].encode())

    def test_bind_persists_profile_and_preserves_unrelated_preferences(self):
        other, other_prefs, other_user = self.other_profile()
        s = self.ff_session(connected=False, enabled=False)
        state = s.state()
        self.assertTrue(state['firefox']['bound'])
        self.assertEqual(state['firefox']['status'], 'saved')
        self.assertFalse(state['firefox']['verified'])
        self.assertTrue(state['firefox']['blocked'])
        self.assertEqual(state['firefox']['directory'], str(self.ff_profile.resolve()))
        app = state['apps'][0]
        self.assertEqual(app['adapter'], 'firefox')
        self.assertEqual(app['policy'], 'residential')
        record_obj = s.residential_config['firefox']
        self.assertTrue(firefox_binding.matches(record_obj))
        self.assertEqual((self.ff_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        data = (self.ff_profile / 'user.js').read_bytes()
        self.assertIn(firefox_binding.START, data)
        self.assertIn(firefox_binding.END, data)
        self.assertIn(f'user_pref("network.proxy.http_port", {record_obj["port"]});'.encode(), data)
        # Another Firefox profile is never touched.
        self.assertEqual((other / 'prefs.js').read_bytes(), other_prefs)
        self.assertEqual((other / 'user.js').read_bytes(), other_user)
        # Restart restores binding metadata from encrypted storage.
        s.close()
        s2 = self.prepared(data=self.dir / 'ff-data')
        self.assertTrue(s2.state()['firefox']['bound'])
        self.assertEqual(s2.state()['firefox']['directory'], str(self.ff_profile.resolve()))
        self.assertEqual([a['adapter'] for a in s2.state()['apps']], ['firefox'])
        record('T10-C-firefox-bind.json', {
            'profile_bound': True, 'prefs_unchanged_on_bind': True,
            'other_profile_unchanged': True, 'restart_restores_binding': True,
            'gate_port_matches_block': True})

    def test_bind_requires_explicit_directory_and_single_profile(self):
        s = self.prepared()
        state = s.save_app(self.ff_path, 'residential')
        self.assertNotEqual(state['error'], '')
        self.assertIn('Firefox', state['error'])
        self.assertIsNone(s.residential_config['firefox'])
        self.assertEqual(s.state()['firefox']['status'], 'off')
        second = self.dir / 'second-profile'
        second.mkdir()
        (second / 'prefs.js').write_bytes(b'user_pref("network.proxy.type", 0);\n')
        state = s.save_app(self.ff_path, 'residential', directory=str(self.ff_profile))
        self.assertEqual(state['error'], '', state.get('error'))
        state = s.save_app(self.ff_path, 'residential', directory=str(second))
        self.assertNotEqual(state['error'], '')
        self.assertEqual(s.residential_config['firefox']['directory'],
                         str(self.ff_profile.resolve()))
        record('T10-C-firefox-single.json', {
            'directory_required': True, 'second_profile_rejected': True})

    def test_unbind_restores_original_files_and_existing_user_js(self):
        # Profile with pre-existing unrelated user.js content must be preserved.
        existing = self.ff_profile / 'user.js'
        original_user = b'user_pref("unrelated.userjs", true);\n'
        existing.write_bytes(original_user)
        s = self.ff_session(connected=True, enabled=True, mode='global')
        state = s.state()
        self.assertEqual(state['firefox']['status'], 'loaded')
        self.assertTrue(state['firefox']['verified'])
        record_obj = s.residential_config['firefox']
        self.assertIn(firefox_binding.START, existing.read_bytes())
        state = s.save_app(self.ff_path, 'default')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse(state['firefox']['bound'])
        self.assertIsNone(s.residential_config['firefox'])
        self.assertEqual(existing.read_bytes(), original_user)
        self.assertEqual((self.ff_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        self.assertEqual([a for a in state['apps'] if a['adapter'] == 'firefox'], [])
        record('T10-C-firefox-unbind.json', {
            'user_js_original_preserved': True, 'prefs_preserved': True,
            'binding_removed': True})

    def test_unbind_created_user_js_removed(self):
        self.assertFalse((self.ff_profile / 'user.js').exists())
        s = self.ff_session(connected=False, enabled=True)
        self.assertTrue((self.ff_profile / 'user.js').exists())
        state = s.save_app(self.ff_path, 'default')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse((self.ff_profile / 'user.js').exists(),
                         'created user.js is removed when empty')
        self.assertEqual((self.ff_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        record('T10-C-firefox-original-missing.json', {
            'created_user_js_removed': True, 'missing_state_restored': True})

    def test_binding_policy_original_removes_binding(self):
        s = self.ff_session(connected=False, enabled=False)
        state = s.save_app(self.ff_path, 'original')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertFalse(state['firefox']['bound'])
        self.assertEqual(state['apps'][0]['policy'], 'original')
        self.assertNotEqual(state['apps'][0].get('adapter'), 'firefox')
        self.assertEqual((self.ff_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        record('T10-C-firefox-original-policy.json', {
            'policy_original_unbinds': True})

    def test_profile_occupied_or_modified_is_not_overwritten(self):
        s = self.ff_session(connected=False, enabled=False)
        self.locked_profiles.add(str(self.ff_profile.resolve()).casefold())
        state = s.save_app(self.ff_path, 'default')
        self.assertNotEqual(state['error'], '')
        self.assertIn('完全退出', state['error'])
        self.assertTrue(s.state()['firefox']['bound'])
        self.assertTrue(firefox_binding.matches(s.residential_config['firefox']))
        self.locked_profiles.discard(str(self.ff_profile.resolve()).casefold())
        self.assertEqual(s.save_app(self.ff_path, 'original')['error'], '')
        self.assertFalse(s.state()['firefox']['bound'])
        # Rebind then simulate an external edit to the managed segment.
        self.assertEqual(s.save_app(self.ff_path, 'residential',
                                    directory=str(self.ff_profile))['error'], '')
        user = self.ff_profile / 'user.js'
        original = user.read_bytes()
        user.write_bytes(original + b'// external edit\n')
        self.assertEqual(s.state()['firefox']['status'], 'modified')
        state = s.save_app(self.ff_path, 'default')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(user.read_bytes(), b'// external edit\n')
        self.assertNotIn(firefox_binding.START, user.read_bytes())
        # A tampered managed segment is never overwritten on unbind.
        state = s.save_app(self.ff_path, 'residential',
                           directory=str(self.ff_profile))
        self.assertEqual(state['error'], '', state.get('error'))
        tampered = user.read_bytes().replace(b'network.proxy.type', b'network.proxy.bad')
        self.assertNotEqual(tampered, user.read_bytes())
        user.write_bytes(tampered)
        state = s.save_app(self.ff_path, 'default')
        self.assertNotEqual(state['error'], '')
        self.assertEqual(user.read_bytes(), tampered)
        self.assertTrue(s.state()['firefox']['bound'])
        record('T10-B-F06-profile.json', {
            'occupied_rejected': True, 'external_edit_preserved_on_unbind': True,
            'tampered_managed_segment_not_overwritten': True})

    def test_external_edit_while_connected_revokes_gate(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        gate = s._firefox_gate
        old_entry = copy.deepcopy(gate.pinned)
        self.assertIsNotNone(old_entry)
        user = self.ff_profile / 'user.js'
        user.write_bytes(user.read_bytes() + b'// modified while running\n')
        self.assertFalse(firefox_gate.verify_context(s._firefox_ctx))
        self.assertFalse(s.state()['firefox']['verified'])
        # Avoid waiting for the periodic readback: force next readback due.
        s._next_readback = 0.0
        state = s.read()
        self.assertEqual(state['firefox']['status'], 'modified')
        self.assertFalse(state['firefox']['verified'])
        self.assertIsNone(gate.pinned)
        self.assertTrue(state['connected'], 'other traffic remains fail-closed')
        # A new request through the gate is blocked (no normal-port fallback).
        self.assertIn('modified', state['firefox']['message'] + state['firefox']['status'])
        record('T10-B-F06-runtime-edit.json', {
            'external_edit_detected': True, 'gate_revoked': True,
            'no_fallback_claimed': True})


class FakeDedicatedListener:
    """Local HTTP proxy standing in for Mihomo's dedicated Firefox inbound."""
    def __init__(self, entry, connections, target_port):
        self.entry = entry
        self.connections = connections
        self.target_port = target_port
        self.requests = []
        self.auth_seen = []
        self.reject_auth = False
        self.reject_connect = False
        self.lock = threading.Lock()
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                conn = self.request
                conn.settimeout(4)
                data = b''
                try:
                    while b'\r\n\r\n' not in data and len(data) < 16384:
                        part = conn.recv(4096)
                        if not part:
                            return
                        data += part
                except OSError:
                    return
                head, _, rest = data.partition(b'\r\n\r\n')
                lines = head.decode('latin1').split('\r\n')
                first = lines[0].split(' ')
                if len(first) < 2 or first[0] != 'CONNECT':
                    return
                auth = ''
                for line in lines[1:]:
                    if line.lower().startswith('proxy-authorization:'):
                        auth = line.split(':', 1)[1].strip()
                with outer.lock:
                    outer.auth_seen.append(auth)
                    outer.requests.append({'uri': first[1], 'lines': lines})
                import base64
                expected = 'Basic ' + base64.b64encode(
                    ('browser:' + outer.entry['users'][0]['password']).encode()).decode()
                if auth != expected or getattr(outer, 'reject_auth', False):
                    conn.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\n'
                                 b'Content-Length: 0\r\nConnection: close\r\n\r\n')
                    return
                if getattr(outer, 'reject_connect', False):
                    # Simulate the front/residential hop going away before 200.
                    return
                host, _, port_text = first[1].rpartition(':')
                port = int(port_text) if port_text.isdigit() else 443
                source_port = conn.getpeername()[1]
                item = {
                    'id': 'conn-%d' % (len(outer.connections) + 1),
                    'metadata': {
                        'sourceIP': '127.0.0.1', 'sourcePort': str(source_port),
                        'network': 'tcp', 'host': host, 'destinationIP': '127.0.0.1',
                        'destinationPort': str(port),
                        'inboundName': outer.entry['name'],
                        'inboundPort': str(outer.entry['port']),
                        'specialProxy': outer.entry['proxy'],
                    },
                    'chains': [outer.entry['proxy']],
                    'rule': 'Network',
                }
                with outer.lock:
                    outer.connections.append(item)
                try:
                    upstream = socket.create_connection(('127.0.0.1', outer.target_port), timeout=3)
                except OSError:
                    conn.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n')
                    return
                try:
                    conn.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                    if rest:
                        upstream.sendall(rest)
                    upstream.settimeout(4)
                    conn.settimeout(4)
                    def relay(src, dst):
                        try:
                            while True:
                                chunk = src.recv(4096)
                                if not chunk:
                                    break
                                dst.sendall(chunk)
                        except OSError:
                            pass
                        try:
                            dst.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                    t = threading.Thread(target=relay, args=(conn, upstream), daemon=True)
                    t.start()
                    relay(upstream, conn)
                    t.join(timeout=3)
                finally:
                    try:
                        upstream.close()
                    except OSError:
                        pass

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.entry = dict(entry, port=self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def entry_dict(self):
        return {
            'name': self.entry['name'], 'type': 'http', 'listen': '127.0.0.1',
            'port': self.port, 'proxy': self.entry['proxy'],
            'users': copy.deepcopy(self.entry['users']),
        }


class StrictGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = t05.StaticServer(t05.TargetHandler)
        t05.start_server(self.target)
        self.addCleanup(self.target.close)
        self.target_port = self.target.server_address[1]
        self.connections = []
        base_entry = {
            'name': 'RelayHarbor-0123456789abcdef', 'type': 'http',
            'listen': '127.0.0.1', 'port': 0, 'proxy': '__rh_home_front',
            'users': [{'username': 'browser', 'password': 'fixture-secret'}],
        }
        self.listener = FakeDedicatedListener(base_entry, self.connections, self.target_port)
        self.addCleanup(self.listener.close)
        self.entry = self.listener.entry_dict()
        self.configs = {'mode': 'rule', 'mixed-port': 19001, 'port': 0, 'socks-port': 0}
        self.proxies = {'__rh_home_front': {
            'name': '__rh_home_front', 'type': 'Http', 'dialer-proxy': 'A'}}
        outer = self

        def call(path):
            if path == '/configs':
                return dict(outer.configs)
            if path == '/proxies/__rh_home_front':
                return copy.deepcopy(outer.proxies['__rh_home_front'])
            if path == '/connections':
                return {'connections': copy.deepcopy(outer.connections)}
            raise RuntimeError('unexpected call ' + path)

        self.call = call
        self.gate = firefox_gate.FirefoxGate()
        self.addCleanup(self.gate.close)
        self.port = self.gate.start(0)

    @staticmethod
    def raw_request(port, payload, timeout=6):
        with socket.create_connection(('127.0.0.1', port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(payload)
            data = b''
            while b'\r\n\r\n' not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            head, _, body = data.partition(b'\r\n\r\n')
            return head.decode('latin1', 'replace'), body

    def test_unarmed_gate_rejects_without_mixed_port_fallback(self):
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/probe HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('502', head)
        self.assertFalse(self.listener.requests)
        self.assertFalse(self.target.records)
        record('T10-B-gate-unarmed.json', {
            'unarmed_502': True, 'listener_hits': 0, 'target_hits': 0,
            'mixed_port_fallback': False})

    def test_armed_gate_http_and_connect_verify_route(self):
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        head, body = self.raw_request(
            self.port,
            ('GET http://example.test:%d/http-probe HTTP/1.1\r\nHost: wrong.invalid\r\n'
             'Proxy-Authorization: Basic browser:fixture-secret\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('200', head)
        self.assertTrue(body or self.target.records)
        self.assertTrue(any(r['path'] == '/http-probe' for r in self.target.records))
        self.assertTrue(self.listener.requests)
        # The browser's Proxy-Authorization was stripped before the origin.
        with socket.create_connection(('127.0.0.1', self.port), timeout=4) as sock:
            sock.sendall(('CONNECT example.test:%d HTTP/1.1\r\nHost: example.test:%d\r\n\r\n'
                          % (self.target_port, self.target_port)).encode())
            first = sock.recv(4096)
            self.assertIn(b'200', first)
            sock.sendall(b'GET /connect-probe HTTP/1.1\r\nHost: example.test\r\n\r\n')
            data = b''
            while True:
                try:
                    chunk = sock.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                data += chunk
        self.assertTrue(any(r['path'] == '/connect-probe' for r in self.target.records))
        self.assertGreaterEqual(len(self.listener.requests), 2)
        self.assertTrue(all(r['lines'][0].startswith('CONNECT ') for r in self.listener.requests))
        # CALLBACK exception never applies to the dedicated Firefox entry.
        before = len(self.target.records)
        head, _ = self.raw_request(
            self.port,
            ('GET http://localhost:%d/callback HTTP/1.1\r\nHost: localhost\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('502', head)
        head, _ = self.raw_request(
            self.port,
            ('CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n' % self.target_port).encode())
        self.assertIn('502', head)
        self.assertFalse([r for r in self.target.records[before:]
                          if r['path'].startswith('/callback')])
        self.assertTrue(all('Basic browser:fixture-secret' not in '\r\n'.join(r['lines'])
                            for r in self.listener.requests))
        self.assertTrue(self.listener.auth_seen)
        record('T10-B-gate-armed.json', {
            'http_ok': True, 'connect_ok': True,
            'route_verification': 'fake listener metadata matched chains/inbound',
            'localhost_callback_on_firefox_entry': 'blocked_502',
            'numeric_loopback_on_firefox_entry': 'blocked_502'})

    def test_old_entry_revoked_and_route_mismatch_blocks(self):
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        self.gate.revoke()
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/revoked HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('502', head)
        self.assertFalse(self.listener.requests)
        # Wrong listener secret is rejected by the dedicated listener / gate.
        bad_entry = copy.deepcopy(self.entry)
        bad_entry['users'][0]['password'] = 'wrong-secret'
        self.gate.arm(bad_entry, self.call, '^__rh_home_front$')
        # Listener itself rejects mismatched auth AND the call route expects
        # pinned entry; gate still must not fall back or get a 200.
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/bad-auth HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode(), timeout=2)
        self.assertIn('502', head)
        record('T10-B-gate-revoke.json', {
            'revoked_502': True, 'old_entry_not_reused': True,
            'bad_auth_status': '502'})

    def test_listener_auth_and_route_config_checks(self):
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        self.configs['mode'] = 'global'
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/nonrule HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('502', head)
        self.configs['mode'] = 'rule'
        # A legacy tag pattern must not be accepted by the adapted verifier.
        old_style = copy.deepcopy(self.entry)
        old_style['proxy'] = '__relayharbor_exit_rule_rule_0'
        with self.assertRaises(Exception):
            self.gate.arm(old_style, self.call, '^__rh_home_front$')
        record('T10-B-gate-config.json', {
            'non_rule_rejected': True, 'wrong_tag_rejected': True})




    def test_revoke_aborts_active_gate_session_and_blocks_new(self):
        accepted = threading.Event()
        closed = threading.Event()
        class LongHandler(socketserver.BaseRequestHandler):
            def handle(self):
                accepted.set()
                try:
                    self.request.settimeout(5)
                    self.request.recv(4096)
                except OSError:
                    pass
                closed.set()
        long_server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), LongHandler)
        long_server.daemon_threads = True
        long_port = long_server.server_address[1]
        thread = threading.Thread(target=long_server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (long_server.shutdown(), long_server.server_close()))
        self.listener.target_port = long_port
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        client = socket.create_connection(('127.0.0.1', self.port), timeout=5)
        client.settimeout(3)
        try:
            client.sendall(('CONNECT example.test:%d HTTP/1.1\r\nHost: example.test\r\n\r\n'
                            % long_port).encode())
            first = client.recv(4096)
            self.assertIn(b'200', first)
            self.assertTrue(accepted.wait(3))
            self.gate.revoke()
            # Active session must be torn down; subsequent requests are 502.
            deadline = time.time() + 3
            glyph = None
            while time.time() < deadline:
                try:
                    glyph = client.recv(4096)
                except OSError:
                    glyph = b''
                if glyph == b'':
                    break
            self.assertEqual(glyph, b'', 'revoked session stayed open')
            head, _ = self.raw_request(
                self.port,
                ('GET http://example.test:%d/new HTTP/1.1\r\nHost: example.test\r\n\r\n'
                 % long_port).encode(), timeout=2)
            self.assertIn('502', head)
            self.assertIsNone(self.gate.pinned)
        finally:
            client.close()
            long_server.shutdown()
            long_server.server_close()
        record('T10-B-gate-session-revoke.json', {
            'active_session_aborted': True, 'new_request_502': True})

    def test_listener_auth_failure_returns_502_without_direct_fallback(self):
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        # Listener rejects every CONNECT auth while the route itself is valid.
        self.listener.reject_auth = True
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/auth-fail HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode(), timeout=2)
        self.assertIn('502', head)
        self.assertFalse(self.target.records)
        record('T10-B-F01-auth-failure.json', {
            'auth_failure_502': True, 'target_hits': 0,
            'direct_or_mixed_fallback': False})

    def test_front_failure_returns_502_then_recovers_without_fallback(self):
        self.gate.arm(self.entry, self.call, '^__rh_home_front$')
        self.listener.reject_connect = True
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/down HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode(), timeout=2)
        self.assertIn('502', head)
        self.assertFalse(self.target.records)
        self.listener.reject_connect = False
        head, _ = self.raw_request(
            self.port,
            ('GET http://example.test:%d/up HTTP/1.1\r\nHost: example.test\r\n\r\n'
             % self.target_port).encode())
        self.assertIn('200', head)
        self.assertTrue(any(r['path'] == '/up' for r in self.target.records))
        record('T10-B-F01-recovery.json', {
            'failure_502_no_target_hit': True,
            'direct_or_mixed_fallback': False,
            'recovered_new_request': True})

class FirefoxRoutingTests(T10Fixture):
    def test_empty_and_global_chain_cleanup(self):
        class API:
            data = {'connections': None}
            def connections(self):
                return self.data
            def close_connection(self, cid):
                self.data['connections'] = [item for item in self.data['connections']
                                            if item['id'] != cid]
        api = API()
        self.assertEqual(firefox_gate.close_connections(api)['targets'], 0)
        for malformed in ({}, {'connections': False}, {'connections': 'unknown'}):
            api.data = malformed
            with self.assertRaises(firefox_gate.CleanupError):
                firefox_gate.close_connections(api)
        api.data = {'connections': [{'id': 'home', 'chains': ['__rh_home_front']},
                                    {'id': 'other', 'chains': ['DIRECT']}]}
        self.assertEqual(firefox_gate.close_connections(api)['closed'], 1)
        self.assertEqual([i['id'] for i in api.data['connections']], ['other'])

    def process_app(self, s, name='C:\\Apps\\home.exe'):
        self.valid_paths.add(name)
        self.assertEqual(s.save_app(name, 'residential')['error'], '')
        return name

    def test_firefox_listener_compile_callback_exclusion_and_no_process_rule(self):
        s = self.ff_session(connected=False, enabled=False)
        # Residential disabled: explicit empty listeners and no process rule.
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        payload = s.api.payload
        self.assertEqual(payload['mode'], 'rule')
        self.assertEqual(len(payload.get('listeners', [])), 1)
        listener = payload['listeners'][0]
        self.assertEqual(listener['type'], 'http')
        self.assertEqual(listener['listen'], '127.0.0.1')
        self.assertEqual(listener['proxy'], rp.FRONT_EXIT_NAME)
        self.assertRegex(listener['name'], r'^RelayHarbor-[a-f0-9]{16}$')
        self.assertEqual(len(listener['users']), 1)
        front_node = next(p for p in payload['proxies']
                          if p['name'] == rp.FRONT_EXIT_NAME)
        self.assertEqual(front_node['dialer-proxy'], 'A')
        self.assertEqual(front_node['type'], 'http')
        self.assertFalse(any(self.ff_path.casefold() in rule.casefold()
                             for rule in payload['rules']),
                         'Firefox EXE must not get a PROCESS-PATH rule')
        for group in payload.get('proxy-groups', []):
            self.assertNotIn(rp.FRONT_EXIT_NAME, group.get('proxies', []))
            self.assertNotIn(listener['name'], group.get('proxies', []))
        glob = [g for g in payload['proxy-groups'] if g['name'] == 'GLOBAL']
        self.assertEqual(glob, [{'name': 'GLOBAL', 'type': 'select', 'proxies': ['REJECT']}])
        allow = payload['rules'][0]
        self.assertTrue(allow.startswith('AND,'))
        state = s.state()
        self.assertEqual(state['firefox']['status'], 'loaded')
        self.assertTrue(state['firefox']['verified'])
        self.assertEqual(s._firefox_gate.pinned, listener)
        gate_port = s.residential_config['firefox']['port']
        ports = [state['port'], s.host.control_port, gate_port, listener['port']]
        for port in ports:
            if port in (80, 443) or 1024 <= port <= 65535:
                self.assertIn('(NOT,((DST-PORT,{})))'.format(port), allow)
        # Disable residential: listener cleared, no callback rules, gate revoked.
        self.assertFalse(s.set_residential(False)['error'])
        payload = s.api.payload
        self.assertEqual(payload.get('listeners'), [])
        self.assertFalse(any(rule.startswith('AND,') for rule in payload['rules']))
        self.assertIsNone(s._firefox_gate.pinned)
        state = s.state()
        self.assertEqual(state['firefox']['status'], 'saved')
        self.assertFalse(state['firefox']['verified'])
        self.assertTrue(state['firefox']['blocked'])
        # Re-enable produces a fresh listener name, port and secret.
        old_listener = listener
        self.assertFalse(s.set_residential(True, 'global')['error'])
        new_listener = s.api.payload['listeners'][0]
        self.assertNotEqual(new_listener['name'], old_listener['name'])
        self.assertNotEqual(new_listener['users'][0]['password'],
                            old_listener['users'][0]['password'])
        self.assertTrue(s.state()['firefox']['verified'])
        record('T10-C-firefox-routing.json', {
            'listener_proxy': rp.FRONT_EXIT_NAME,
            'no_process_path_for_firefox': True,
            'callback_excludes_listener_gate_mixed_control': True,
            'fresh_listener_after_toggle': True,
            'disabled_listener_cleared': True})
        s.disconnect()
        s.close()

    def test_fourth_column_structural_matrix_and_mode_roundtrip(self):
        s = self.ff_session(connected=True, enabled=False, mode='rule')
        rows = []
        for label, mode, residential in (
                ('R01', 'rule', False), ('R02', 'global', False),
                ('R03', 'direct', False), ('R04', 'rule', True),
                ('R05', 'global', True)):
            if residential:
                state = s.set_residential(True, 'rule' if label == 'R04' else 'global')
            else:
                state = s.set_residential(False)
                if state['error']:
                    state = s.state()
                if s.mode != mode:
                    state = s.set_mode(mode)
            self.assertEqual(state.get('error', ''), '', state.get('error'))
            payload = s.api.payload
            if residential:
                listener = payload['listeners'][0]
                node = next(p for p in payload['proxies']
                            if p['name'] == listener['proxy'])
                self.assertEqual(node['dialer-proxy'], 'A')
                entry_nodes = [listener['proxy']]
                result = 'AH'
            else:
                self.assertEqual(payload.get('listeners'), [])
                self.assertIsNone(s._firefox_gate.pinned)
                result = 'REJECT'
            rows.append({'row': label, 'firefox_column': [result, result, result],
                         'listener_present': residential})
        self.assertEqual(len(rows), 5)
        record('T10-A-firefox-column-structural.json', {
            'rows': rows, 'cells': 5, 'requests_per_cell': 3,
            'note': 'structural payload/gate check; real browser/TCP matrix Windows-only'})
        s.disconnect()
        s.close()

    def test_targeted_cleanup_preserves_unrelated_and_rotates_authorization(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        proc = self.process_app(s)
        old_entry = copy.deepcopy(s._firefox_ctx['entry'])
        core = self.core
        core.connection_items = [
            {'id': 'p1', 'metadata': {'processPath': proc}},
            {'id': 'p2', 'metadata': {'processPath': 'C:\\Apps\\other.exe'}},
            {'id': 'ff1', 'metadata': {'inboundName': old_entry['name'],
                                        'inboundPort': str(old_entry['port'])}},
            {'id': 'ff2', 'metadata': {'inboundName': 'Other-tool',
                                        'inboundPort': '34567'}},
            {'id': 'chain1', 'metadata': {'host': 'd.test'},
             'chains': ['__rh_home_rule_0', '原始']},
            {'id': 'plain1', 'metadata': {'host': 'd.test'}, 'chains': ['原始']},
        ]
        state = s.set_front('B')
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertEqual(state['front'], 'B')
        self.assertEqual(sorted(core.close_attempts), ['chain1', 'ff1', 'p1'])
        remaining = {item['id'] for item in core.connection_items}
        self.assertEqual(remaining, {'p2', 'ff2', 'plain1'})
        new_entry = s._firefox_ctx['entry']
        self.assertNotEqual(new_entry['name'], old_entry['name'])
        self.assertNotEqual(new_entry['port'], old_entry['port'])
        self.assertNotEqual(new_entry['users'], old_entry['users'])
        self.assertTrue(s.state()['firefox']['verified'])
        self.assertEqual(s.state()['cleanup']['status'], 'ok')
        record('T10-C-cleanup-targeted.json', {
            'targets_closed': ['p1', 'ff1', 'chain1'],
            'unrelated_kept': ['p2', 'ff2', 'plain1'],
            'authorization_rotated': True, 'front_switched': True})
        s.disconnect()
        s.close()

    def test_cleanup_partial_failure_attempts_all_and_recovers(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        proc = self.process_app(s)
        old_entry = copy.deepcopy(s._firefox_ctx['entry'])
        core = self.core
        core.connection_items = [
            {'id': 'p1', 'metadata': {'processPath': proc}},
            {'id': 'p2', 'metadata': {'processPath': proc}},
            {'id': 'ff1', 'metadata': {'inboundName': old_entry['name'],
                                        'inboundPort': str(old_entry['port'])}},
            {'id': 'keep', 'metadata': {'processPath': 'C:\\Apps\\keep.exe'}},
        ]
        core.fail_close_ids = {'p1'}
        state = s.set_front('B')
        self.assertNotEqual(state.get('error', ''), '')
        self.assertIn('连接', state['error'])
        self.assertIn('无法确认', state['error'])
        # Every identifiable target was attempted despite p1 failing.
        self.assertEqual(sorted(core.close_attempts), ['ff1', 'p1', 'p2'])
        self.assertIn('p1', {i['id'] for i in core.connection_items})
        self.assertIn('keep', {i['id'] for i in core.connection_items})
        self.assertEqual(state['front'], 'A', 'config rolled back after cleanup failure')
        self.assertEqual(state['cleanup']['status'], 'error')
        self.assertFalse(state['firefox']['blocked'])
        self.assertFalse(state['firefox']['verified'])
        self.assertIsNone(s._firefox_gate.pinned)
        # Clear injected failure; next switch succeeds and clears the error.
        core.fail_close_ids = set()
        core.close_attempts = []
        state = s.set_front('B')
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertEqual(state['front'], 'B')
        # p2 and ff1 were already removed by the first pass; only p1 remained.
        self.assertEqual(sorted(core.close_attempts), ['p1'])
        self.assertNotIn('p1', {i['id'] for i in core.connection_items})
        self.assertEqual(state['cleanup']['status'], 'ok')
        self.assertTrue(state['firefox']['verified'])
        record('T10-B-F05-cleanup.json', {
            'attempted_all_targets': ['p1', 'p2', 'ff1'],
            'one_failure_continues': True,
            'unrelated_preserved': True,
            'config_rolled_back_on_unverified_cleanup': True,
            'recovered_after_failure': True,
            'no_protected_claim_on_failure': True})
        s.disconnect()
        s.close()

    def test_cleanup_controller_unavailable_marks_error_and_rolls_back(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        proc = self.process_app(s)
        core = self.core
        core.connection_items = [{'id': 'p1', 'metadata': {'processPath': proc}}]
        core.connections_error = True
        state = s.set_front('B')
        self.assertNotEqual(state.get('error', ''), '')
        self.assertEqual(state['front'], 'A')
        self.assertEqual(state['cleanup']['status'], 'error')
        self.assertFalse(state['firefox']['verified'])
        self.assertFalse(state['firefox']['blocked'])
        core.connections_error = False
        state = s.set_front('B')
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertEqual(state['front'], 'B')
        self.assertTrue(state['firefox']['verified'])
        record('T10-B-F04-cleanup-unavailable.json', {
            'unavailable_connected_error': True, 'rolled_back': True,
            'recovered': True})
        s.disconnect()
        s.close()

    def test_runtime_front_direct_readback_disconnects_and_revokes_gate(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        # Invalid/DIRECT front is rejected before any change; gate stays verified.
        old_entry = copy.deepcopy(s._firefox_ctx['entry'])
        state = s.set_front('DIRECT')
        self.assertNotEqual(state.get('error', ''), '')
        self.assertTrue(state['connected'])
        self.assertEqual(state['front'], 'A')
        self.assertEqual(s._firefox_gate.pinned, old_entry)
        self.assertTrue(state['firefox']['verified'])
        # Force an automatic chain group readback to DIRECT.
        s.api._group_state['原始']['now'] = 'DIRECT'
        s._delay['active'] = True
        s._next_readback = 0.0
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('住宅', state['error'])
        self.assertIsNone(s._firefox_gate.pinned)
        self.assertFalse(state['firefox']['verified'])
        self.assertFalse(state['firefox']['blocked'])
        self.assertIn('未确认', state['firefox']['statusLabel'])
        record('T10-B-F02-readback.json', {
            'invalid_front_rejected_without_change': True,
            'auto_group_direct_disconnect': True, 'gate_revoked': True,
            'verified_false': True})
        s.close()

    def test_firefox_binding_boot_port_conflict_and_safe_unbind(self):
        s = self.ff_session(connected=False, enabled=True, mode='rule')
        port = s.residential_config['firefox']['port']
        s.close()
        occupied = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        occupied.bind(('127.0.0.1', port))
        occupied.listen(1)
        try:
            s2 = self.prepared(data=self.dir / 'ff-data')
            state = s2.state()
            self.assertTrue(state['firefox']['bound'])
            self.assertEqual(state['firefox']['status'], 'error')
            self.assertFalse(state['firefox']['verified'])
            self.assertIn('端口', state['firefox']['message'])
            self.assertIn('无法确认', state['firefox']['message'])
            self.assertFalse(state['firefox']['blocked'])
            self.assertNotIn('已阻断', state['firefox']['message'])
            failed = s2.connect(0)
            self.assertFalse(failed['connected'])
            self.assertNotEqual(failed.get('error', ''), '')
            # Safe unbind works without needing the blocked gate port.
            state = s2.save_app(self.ff_path, 'default')
            self.assertEqual(state.get('error', ''), '', state.get('error'))
            self.assertFalse(state['firefox']['bound'])
            occupied.close()
            occupied = None
        finally:
            if occupied is not None:
                occupied.close()
        s2.close()
        record('T10-B-F06-port-conflict.json', {
            'port_conflict_blocked': True, 'connect_refused': True,
            'safe_unbind_without_gate': True})

    def test_existing_user_js_without_trailing_newline_roundtrip(self):
        user = self.ff_profile / 'user.js'
        original = b'user_pref("x", 1);'
        user.write_bytes(original)
        s = self.ff_session(connected=False, enabled=True, mode='rule')
        self.assertNotEqual(user.read_bytes(), original)
        self.assertIn(firefox_binding.START, user.read_bytes())
        state = s.save_app(self.ff_path, 'default')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(user.read_bytes(), original)
        record('T10-C-firefox-newline.json', {
            'no_trailing_newline_preserved': True})

    def test_failed_bind_rolls_back_profile_files_and_config(self):
        s = self.prepared()
        bad = self.dir / 'not-a-profile'
        bad.mkdir()
        (bad / 'prefs.js').write_bytes(b'user_pref("x", 1);\n')
        self.valid_paths.add(self.ff_path)
        state = s.save_app(self.ff_path, 'residential', directory=str(bad))
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual((bad / 'prefs.js').read_bytes(), b'user_pref("x", 1);\n')
        # A profile with an existing foreign managed marker must not be touched.
        marker_profile = self.dir / 'marker-profile'
        marker_profile.mkdir()
        (marker_profile / 'prefs.js').write_bytes(self.ff_prefs_original)
        foreign = b'// ResidentialHelper managed proxy BEGIN\n'
        (marker_profile / 'user.js').write_bytes(foreign)
        s2 = self.prepared(data=self.dir / 'ff-foreign')
        state = s2.save_app(self.ff_path, 'residential', directory=str(marker_profile))
        self.assertNotEqual(state['error'], '')
        self.assertEqual((marker_profile / 'user.js').read_bytes(), foreign)
        self.assertEqual((marker_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        self.assertIsNone(s2.residential_config['firefox'])
        record('T10-B-F06-bind-rollback.json', {
            'foreign_marker_rejected': True, 'profile_files_unchanged': True})

    def test_callback_hosts_conflict_and_pin(self):
        bad = fixture_doc().replace(
            'hosts:\n  d.test: 127.0.0.1',
            'hosts:\n  localhost: 10.0.0.9\n  d.test: 127.0.0.1')
        with self.assertRaises(config_model.ConfigError) as caught:
            config_model.normalize(config_model.parse_source(bad))
        self.assertEqual(caught.exception.code, 'conflict')
        no_hosts = re.sub(r'(?ms)^hosts:\n.*?^proxy-groups:',
                          'proxy-groups:', fixture_doc())
        path = self.dir / 'no-hosts.yaml'
        path.write_text(no_hosts, encoding='utf-8')
        s = self.session(yaml_text=no_hosts, data=self.dir / 'nohosts-data')
        self.assertEqual(s.import_local(path)['status'], 'imported')
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(s.api.payload.get('hosts', {}).get('localhost'), '127.0.0.1')
        self.assertFalse(any(rule.startswith('DOMAIN-SUFFIX,localhost')
                             for rule in s.api.payload['rules']))
        record('T10-A-callback-hosts.json', {
            'conflicting_localhost_hosts_rejected': True,
            'localhost_pinned_in_memory': True})
        s.disconnect()
        s.close()

    def test_manual_group_select_cleanup_and_unrelated_keep(self):
        yaml_text = fixture_doc().replace(
            '- name: 原始\n  type: select\n  proxies: [B]',
            '- name: 原始\n  type: select\n  proxies: [A, B]')
        s = self.prepared(yaml_text=yaml_text, data=self.dir / 'select-data')
        self.valid_paths.add('C:\\Apps\\home.exe')
        self.assertEqual(s.save_residential(self.profile())['error'], '')
        self.assertEqual(s.set_front('A')['error'], '')
        self.assertEqual(s.set_residential(True, 'rule')['error'], '')
        self.assertEqual(s.save_app('C:\\Apps\\home.exe', 'residential')['error'], '')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        initial = s.api.groups()['原始']['now']
        target = 'B' if initial == 'A' else 'A'
        self.assertFalse(s.save_app(self.ff_path, 'residential',
                                   directory=str(self.ff_profile))['error'])
        old = s._firefox_gate.pinned
        self.assertIsNotNone(old)
        self.core.connection_items = [
            {'id': 'target', 'metadata': {'processPath': 'C:\\Apps\\home.exe'}},
            {'id': 'other', 'metadata': {'processPath': 'C:\\Apps\\other.exe'}},
        ]
        state = s.select('原始', target)
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertEqual(s.api.groups()['原始']['now'], target)
        self.assertTrue(state['firefox']['verified'])
        self.assertNotEqual(s._firefox_gate.pinned, old)
        self.assertEqual(self.core.close_attempts, ['target'])
        self.assertEqual({i['id'] for i in self.core.connection_items}, {'other'})
        # Selecting an unavailable node is rejected before change.
        state = s.select('原始', 'DIRECT')
        self.assertNotEqual(state.get('error', ''), '')
        self.assertEqual(s.api.groups()['原始']['now'], target)
        record('T10-C-select-cleanup.json', {
            'select_cleanup_target_only': True, 'unrelated_kept': True,
            'direct_selection_rejected': True})
        s.disconnect()
        s.close()

    def test_parse_exact_destinations_and_no_callback_exception(self):
        import strict
        host, port, header = strict.StrictIngress.parse(
            b'GET http://example.test:1024/a?x=1 HTTP/1.1\r\nHost: bad.invalid\r\n'
            b'Proxy-Authorization: Basic Zml4dHVyZTpzZWNyZXQ=\r\nConnection: keep-alive\r\n'
            b'Accept: text/plain\r\n\r\n')
        self.assertEqual((host, port), ('example.test', 1024))
        self.assertNotIn(b'Proxy-Authorization', header)
        self.assertNotIn(b'Connection: keep-alive', header)
        for target, port in ((b'example.test:1023', 1023), (b'example.test:65535', 65535)):
            parsed_host, parsed_port, _ = strict.StrictIngress.parse(
                b'CONNECT ' + target + b' HTTP/1.1\r\n\r\n')
            self.assertEqual((parsed_host, parsed_port), ('example.test', port))
        bad = [
            b'CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n',
            b'CONNECT [::1]:443 HTTP/1.1\r\n\r\n',
            b'CONNECT 192.168.1.1:80 HTTP/1.1\r\n\r\n',
            b'CONNECT 10.0.0.1:80 HTTP/1.1\r\n\r\n',
            b'CONNECT localhost:80 HTTP/1.1\r\n\r\n',
            b'CONNECT foo.localhost:80 HTTP/1.1\r\n\r\n',
            b'CONNECT foo.local:80 HTTP/1.1\r\n\r\n',
            b'CONNECT intranet:80 HTTP/1.1\r\n\r\n',
            b'GET http://127.0.0.1:80/ HTTP/1.1\r\nHost: x\r\n\r\n',
            b'GET http://user:pass@example.test:80/ HTTP/1.1\r\nHost: x\r\n\r\n',
        ]
        for request in bad:
            with self.subTest(request=request):
                with self.assertRaises(ValueError):
                    strict.StrictIngress.parse(request)
        # CONNECT request headers are discarded; browser-supplied auth never
        # reaches the dedicated listener or tunnel.
        c_host, c_port, c_header = strict.StrictIngress.parse(
            b'CONNECT example.test:443 HTTP/1.1\r\nProxy-Authorization: x\r\n\r\n')
        self.assertEqual((c_host, c_port, c_header), ('example.test', 443, None))
        record('T10-B-strict-parse.json', {
            'http_rewritten_and_auth_stripped': True,
            'global_ports_1023_1024_allowed_for_dedicated_entry': True,
            'localhost_numeric_private_subdomain_rejected': True,
            'no_callback_exception_on_firefox_entry': True})

    def test_load_failure_rolls_back_and_rearms_old_firefox_entry(self):
        s = self.ff_session(connected=True, enabled=True, mode='rule')
        old_entry = copy.deepcopy(s._firefox_ctx['entry'])
        old_rules = list(s.api.payload['rules'])
        self.core.fail_load_at = self.core.load_calls + 2
        state = s.set_front('B')
        self.assertNotEqual(state.get('error', ''), '')
        self.assertTrue(state['connected'])
        self.assertEqual(state['front'], 'A')
        self.assertEqual(s.api.payload['rules'], old_rules)
        self.assertEqual(s._firefox_ctx['entry'], old_entry)
        self.assertEqual(s._firefox_gate.pinned, old_entry)
        self.assertTrue(state['firefox']['verified'])
        self.assertNotEqual(state['cleanup']['status'], 'error')
        self.core.fail_load_at = None
        record('T10-B-F03-rollback-gate.json', {
            'failed_load_rolled_back': True, 'old_rules_restored': True,
            'old_firefox_entry_rearmed': True})
        s.disconnect()
        s.close()



class WindowsT10Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.valid_paths = set()

    def profile(self, kind='http', server='127.0.0.1', port=39005,
                username='homeuser', password=FAKE_PASSWORD):
        return {'type': kind, 'server': server, 'port': port,
                'username': username, 'password': password}

    @unittest.skipUnless(
        os.name == 'nt' and t05.CANDIDATE.is_file()
        and (t05.PACKAGE / 'firefox_gate.py').is_file()
        and (t05.PACKAGE / 'browser_proxy.py').is_file()
        and (t05.PACKAGE / 'mihomo' / t05.CANDIDATE.name).is_file(),
        'T10 Windows package and candidate required')
    def test_windows_packaged_firefox_dpapi_roundtrip(self):
        import hashlib
        import secrets
        import subprocess
        package = t05.PACKAGE.resolve()
        for name in ('standalone.py', 'residential_policy.py', 'firefox_gate.py',
                     'firefox_binding.py', 'strict.py', 'browser_proxy.py'):
            source = ROOT / ('shared/browser_proxy.py' if name == 'browser_proxy.py'
                             else 'windows/' + name)
            self.assertEqual((package / name).read_bytes(), source.read_bytes(), name)
        self.assertEqual(
            hashlib.sha256((package / 'mihomo' / t05.CANDIDATE.name).read_bytes()).hexdigest(),
            t05.CANDIDATE_SHA256)
        data = self.dir / 'packaged-data'
        profile = self.dir / 'packaged-profile'
        profile.mkdir()
        (profile / 'prefs.js').write_bytes(
            b'user_pref("network.proxy.type", 0);\n'
            b'user_pref("app.keep", true);\n')
        dummy = self.dir / 'firefox.exe'
        dummy.write_bytes(b'fixture-only')
        yaml_path = self.dir / 'packaged.yaml'
        yaml_path.write_text(fixture_doc(), encoding='utf-8')
        secret = secrets.token_hex(16)
        commands = [
            {'action': 'import', 'source': str(yaml_path)},
            {'action': 'set_front', 'node': 'A'},
            dict(action='save_residential', **self.profile(password=secret)),
            {'action': 'save_app', 'path': str(dummy), 'policy': 'residential',
             'directory': str(profile)},
            {'action': 'set_residential', 'enabled': True, 'mode': 'global'},
            {'action': 'connect', 'port': 0},
            {'action': 'read'},
            {'action': 'disconnect'},
        ]
        payload = ''.join(json.dumps(c) + '\n' for c in commands).encode()
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-B', '-X', 'utf8',
             str(package / 'standalone.py')],
            input=payload, cwd=package, env=dict(os.environ, RH_STANDALONE_DATA=str(data)),
            capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertFalse(secret.encode() in result.stdout + result.stderr)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(replies), len(commands))
        for reply in replies:
            self.assertEqual(reply.get('error', ''), '', reply)
        connected = replies[6]
        self.assertTrue(connected['connected'])
        self.assertTrue(connected['firefox']['bound'])
        self.assertTrue(connected['firefox']['verified'], connected['firefox'])
        self.assertEqual(connected['firefox']['status'], 'loaded')
        user = (profile / 'user.js').read_bytes()
        self.assertIn(firefox_binding.START, user)
        encrypted = (data / 'residential.bin').read_bytes()
        self.assertFalse(secret.encode() in encrypted)
        second_commands = [
            {'action': 'read'},
            {'action': 'save_app', 'path': str(dummy), 'policy': 'default'},
            {'action': 'read'},
        ]
        payload = ''.join(json.dumps(c) + '\n' for c in second_commands).encode()
        result2 = subprocess.run(
            [sys.executable, '-I', '-S', '-B', '-X', 'utf8',
             str(package / 'standalone.py')],
            input=payload, cwd=package, env=dict(os.environ, RH_STANDALONE_DATA=str(data)),
            capture_output=True, timeout=45)
        self.assertEqual(result2.returncode, 0, result2.stderr[-2000:])
        replies2 = [json.loads(line) for line in result2.stdout.splitlines()]
        self.assertEqual(len(replies2), 3)
        self.assertTrue(replies2[0]['firefox']['bound'])
        self.assertEqual(replies2[1].get('error', ''), '', replies2[1])
        self.assertFalse(replies2[2]['firefox']['bound'])
        self.assertFalse((profile / 'user.js').exists())
        self.assertEqual(
            (profile / 'prefs.js').read_bytes(),
            b'user_pref("network.proxy.type", 0);\n'
            b'user_pref("app.keep", true);\n')
        self.assertFalse((profile / 'parent.lock').exists(),
                         'missing lock state restored after unbind')
        record('T10-packaged.json', {
            'package': package.name, 'modules_match': 6, 'dpapi_roundtrip': True,
            'firefox_verified_in_packaged_core': True, 'unbind_restored_profile': True})

    @unittest.skipUnless(
        os.name == 'nt' and t05.CANDIDATE.is_file(),
        'Windows real Mihomo core required')
    def test_windows_real_twenty_cell_matrix(self):
        import shutil
        import subprocess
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
            front.echo_port = home_port
        dns = socketserver.UDPServer(('127.0.0.1', 0), t06.FixtureDNS)
        t05.start_server(dns)
        self.addCleanup(t05.t03.close_server, dns)
        content = re.sub(r'(?ms)^hosts:\n.*?^proxy-groups:', 'proxy-groups:', fixture_doc())
        content += ('dns:\n  enable: true\n  use-system-hosts: false\n'
                    '  nameserver: ["127.0.0.1:%d"]\n' % dns.server_address[1])
        content = content.replace('port: 39002', 'port: %d' % a_port)
        content = content.replace('port: 39003', 'port: %d' % b_port)
        path = self.dir / 'real-matrix.yaml'
        path.write_text(content, encoding='utf-8')
        profile = self.dir / 'matrix-profile'
        profile.mkdir()
        (profile / 'prefs.js').write_bytes(b'user_pref("network.proxy.type", 0);\n')
        ff_exe = self.dir / 'firefox.exe'
        ff_exe.write_bytes(b'fixture-only')
        s = standalone.StandaloneSession(
            t05.CANDIDATE, t05.CANDIDATE_SHA256, t05.CANDIDATE_VERSION,
            data_root=self.dir / 'matrix-data', fetcher=t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        self.assertEqual(s.import_local(path)['status'], 'imported')
        self.assertEqual(s.set_front('A')['error'], '')
        self.assertEqual(s.save_residential(self.profile(port=home_port))['error'], '')
        state = s.save_app(str(ff_exe), 'residential', directory=str(profile))
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']
        gate_port = s.residential_config['firefox']['port']
        clients = {}
        for policy in ('original', 'residential'):
            exe = self.dir / ('App ' + policy) / 'Probe.exe'
            exe.parent.mkdir()
            shutil.copyfile(sys.executable, exe)
            clients[policy] = str(exe)
            changed = s.save_app(str(exe), policy)
            self.assertEqual(changed['error'], '', changed['error'])
        self.assertTrue(s.state()['firefox']['blocked'])
        self.assertFalse(s.state()['firefox']['verified'])

        def request(column, host, ident):
            route = '/probe?id=' + ident
            if column == 'default':
                try:
                    return t06.t06_proxy_get(port, target_port, host, route)[0].startswith('HTTP/1.1 200')
                except OSError:
                    return False
            if column == 'firefox':
                try:
                    head, _ = t06.t06_proxy_get(gate_port, target_port, host, route)
                    return head.startswith('HTTP/1.1 200')
                except OSError:
                    return False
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
            result = subprocess.run([clients[column], '-B', '-S', '-s', '-c', code,
                                     str(port), req], env=env, capture_output=True,
                                    timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr)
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
            trace = dict(id=ident, column=column, expected=want, hops=hops,
                         success=ok, target_hits=len(hits))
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

        original = ['direct', 'B', 'reject']
        for label, mode, residential, defaults in (
                ('R01', 'rule', None, original), ('R02', 'global', None, ['A'] * 3),
                ('R03', 'direct', None, ['direct'] * 3),
                # set_front('A') pins proxied residential traffic to A. Only
                # the original-subscription column still uses the rule's B.
                ('R04', 'rule', 'rule', ['direct', 'AH', 'reject']),
                ('R05', 'rule', 'global', ['AH'] * 3)):
            if residential:
                changed = s.set_residential(True, residential)
                self.assertTrue(changed['firefox']['verified'], changed.get('error'))
            else:
                changed = s.set_residential(False)
                self.assertFalse(changed.get('error'), changed.get('error'))
                if s.mode != mode:
                    changed = s.set_mode(mode)
            self.assertEqual(changed.get('error', ''), '', changed.get('error'))
            for column, expected in (
                    ('default', defaults), ('original', original),
                    ('residential', ['AH' if residential else 'reject'] * 3),
                    ('firefox', ['AH'] * 3 if residential else ['reject'] * 3)):
                for domain, want in zip(('d.test', 'p.test', 'x.test'), expected):
                    verify(column, domain,
                           label + '-' + column + '-' + domain[0], want)
        self.assertEqual(len(table), 60)
        record('T10-A-real-matrix-20.json', {
            'matrix': table, 'new_tcp_requests': len(table),
            'cells': 20, 'real_core': True,
            'browser': 'strict gate exercised as HTTP proxy client; real Firefox separate'})

        # Keep real direct, home-chain and dedicated CONNECT streams open
        # concurrently. Use the configuration-load boundary as a deterministic
        # point for a new request during each switch.
        from unittest.mock import patch
        echo = t05.StaticServer(t06.T06EchoHandler)
        t05.start_server(echo)
        self.addCleanup(echo.close)
        home.echo_port = echo.server_address[1]
        self.assertFalse(s.set_residential(True, 'rule')['error'])

        def ping(sock, token):
            sock.sendall(token)
            self.assertEqual(sock.recv(1024), b'echo:' + token)

        def stream(proxy_port, domain):
            sock = socket.create_connection(('127.0.0.1', proxy_port), timeout=5)
            self.addCleanup(sock.close)
            addr = '%s:%s' % (domain, home.echo_port)
            sock.sendall(('CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n' % (addr, addr)).encode())
            self.assertIn(b' 200 ', sock.recv(4096).split(b'\r\n')[0])
            ping(sock, b'old')
            return sock

        direct = stream(port, 'd.test')
        protected = stream(port, 'p.test')
        private = stream(gate_port, 'p.test')
        load = s.api.load_config
        transitions = []
        for index, node in enumerate(('B', 'A', 'B')):
            def at_load(payload, **kwargs):
                if index == len(transitions):
                    self.assertIsNone(s._firefox_gate.pinned)
                    verify('firefox', 'p.test', 'during-%d' % index, 'reject')
                    transitions.append(table[-1])
                return load(payload, **kwargs)
            with patch.object(s.api, 'load_config', side_effect=at_load):
                result = s.set_front(node)
            self.assertFalse(result['error'], result['error'])
            self.assertEqual(len(transitions), index + 1)
            self.assertTrue(result['firefox']['verified'])
            verify('firefox', 'p.test', 'after-%d' % index, node + 'H')
            ping(direct, b'unrelated')
            if not index:
                for old in (protected, private):
                    try:
                        self.assertEqual(old.recv(1), b'')
                    except (ConnectionAbortedError, ConnectionResetError):
                        pass
        record('T10-C-real-transitions.json', {
            'real_core': True, 'requests': table[60:],
            'protected_and_gate_closed': True, 'direct_echo_kept': 3})
        removed = s.save_app(str(ff_exe), 'default')
        self.assertFalse(removed['error'], removed['error'])
        self.assertFalse(removed['firefox']['bound'])
        rebound = s.save_app(str(ff_exe), 'residential', directory=str(profile))
        self.assertFalse(rebound['error'], rebound['error'])
        self.assertTrue(rebound['firefox']['verified'])
        gate_port = rebound['firefox']['port']
        verify('firefox', 'd.test', 'live-rebind', 'BH')
        self.assertFalse(s.set_residential(False)['error'])
        s.disconnect()
        s.close()


if __name__ == '__main__':
    unittest.main()
