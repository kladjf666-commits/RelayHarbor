"""Offline fixtures for operation logging and residential checks."""
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import test_t07
import diagnostics as diag


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = diag.Timeline(self.root)

    def test_log_rotation_and_export(self):
        self.log.limit = 520
        self.log.keep = 3
        for i in range(30):
            self.log.emit('test', number=i)
        self.assertEqual(len(self.log.files()), 3)
        (self.log.directory / 'trace-custom.jsonl').write_bytes(b'private')
        with zipfile.ZipFile(self.log.directory / self.log.export()) as archive:
            self.assertEqual(len(archive.namelist()), 3)
            self.assertNotIn('trace-custom.jsonl', archive.namelist())
            seq = [json.loads(row)['seq'] for name in archive.namelist()
                   for row in archive.read(name).splitlines()]
            self.assertEqual(seq, sorted(set(seq)))
            self.assertEqual(seq[-1], 31)

    def test_bad_directory_does_not_break_session(self):
        bad = self.root / 'file'
        bad.write_text('x')
        log = diag.Timeline(bad)
        log.emit('test')
        self.assertTrue(log.issue)
        self.assertEqual(bad.read_text(), 'x')

    def test_commands_and_warning_tail(self):
        session = test_t07.standalone.StandaloneSession(None, data_root=self.root)
        try:
            session.handle(dict(action='invalid', password='private1', url='https://example.test/key'))
            session.handle(dict(action='read'))
            session.handle(dict(action='read'))
        finally:
            session.close()
        core = self.root / 'core.log'
        core.write_bytes(b'actual error: mock\npart')
        host = SimpleNamespace(directory=self.root, pid=42)
        self.log.core(host)
        self.log.core(host)
        self.log.core(host, final=True)
        text = ''.join(p.read_text(encoding='utf8') for p in self.log.files())
        self.assertNotIn('private1', text)
        self.assertNotIn('example.test', text)
        self.assertEqual(text.count('actual error: mock'), 1)
        rows = [json.loads(s) for s in text.splitlines()]
        self.assertEqual(sum(s['event']=='state' for s in rows), 1)
        self.assertEqual([s['lines'] for s in rows if s['event']=='mihomo.log'][-1], ['part'])

    def test_http_layers(self):
        for code in [200, 403, 407, 502]:
            a, b = socket.socketpair()
            with a, b:
                b.sendall(f'HTTP/1.1 {code} Reason\r\nX-Proxy-Error: case-99\r\nSet-Cookie: private\r\n\r\n'.encode())
                out = diag.request(a, 'CONNECT', 'atlas.test:443', {'username':'tester', 'password':'password'})
                self.assertEqual(out['code'], code)
                self.assertEqual(out['headers'], {'x-proxy-error':'case-99'})
                self.assertIn(b'Proxy-Authorization: Basic ', b.recv(1024))
        self.assertEqual(diag.endpoint({'server':'::1', 'port':2222}), '[::1]:2222')
        self.assertIn('住宅 CONNECT 403', diag.describe({'home':{'code':403}}))
        self.assertEqual('HTTP 403', diag.describe({'home':{'code':200}, 'head':{'code':403}}))

    def test_bare_marker_disconnect_and_http_status_are_distinct(self):
        profile = {'server':'home.test', 'port':80}
        bridge = SimpleNamespace(ingress=None, listener=lambda: {'port':2345, 'users':[{}]})
        host = SimpleNamespace(pid=42)
        outcomes = []
        for data in (b'', b'444', b'HTTP/1.1 444 Closed\r\n\r\n'):
            client = unittest.mock.Mock()
            client.getsockname.return_value = ('127.0.0.1', 3456)
            client.makefile.side_effect = [io.BytesIO(b'HTTP/1.1 200 OK\r\n\r\n'), io.BytesIO(data)]
            with patch.object(diag.core_host, '_loopback_listener_pid', return_value=42), \
                    patch.object(diag.core_host, '_loopback_connection_pid', return_value=42), \
                    patch.object(diag.socket, 'create_connection', return_value=client), \
                    patch.object(diag.https_trust, 'client_context') as tls:
                outcome = diag.probe(host, (), bridge, profile, 'atlas.test', True, lambda **kw: None, lambda: None)
                tls.assert_not_called()
                outcomes.append(outcome)
        eof, bare, http = outcomes
        self.assertEqual(eof['home']['error'], 'RemoteDisconnected')
        self.assertEqual(bare['home']['rawStatusLine'], '444')
        self.assertNotIn('code', bare['home'])
        self.assertIn('非 HTTP 状态行', diag.describe(bare))
        self.assertEqual(diag.describe(http), '住宅 CONNECT 444')
        summary = diag.explain([('chatgpt', {}, eof), ('claude', {}, eof), ('gemini', {}, bare)])
        self.assertIn('2 站未返回状态行', summary)
        self.assertIn('1 站响应首行格式错误', summary)

    def test_evidence_matching(self):
        host = SimpleNamespace(pid=42)
        bridge = SimpleNamespace(_proc=SimpleNamespace(pid=43))
        self.log.emit('xray.log', pid=43, line='[Info] [456] request tcp:atlas.test:443')
        self.log.emit('xray.log', pid=43, line='[Info] [555] failed to process outbound other')
        self.log.emit('xray.log', pid=43, line='[Info] [456] failed to process outbound DNS')
        outcome = {'verify':{'source':2222}}
        self.assertIn('DNS', self.log.evidence(0, 'atlas.test', outcome, host, bridge))
        self.assertFalse(self.log.evidence(0, 'other.test', outcome, host, bridge))
        self.assertFalse(self.log.evidence(self.log.serial, 'atlas.test', outcome, host, bridge))

    def test_entry_tls_failure_never_sends_residential_auth(self):
        client = unittest.mock.Mock()
        client.getsockname.return_value = ('127.0.0.1', 3456)
        client.makefile.return_value = io.BytesIO(b'HTTP/1.1 200 OK\r\n\r\n')
        bridge = SimpleNamespace(ingress=None, listener=lambda: {'port':2233, 'users':[{}]})
        profile = {'server':'home.test','port':443,'username':'local','password':'private'}
        with patch.object(diag.core_host, '_loopback_listener_pid', return_value=42), \
                patch.object(diag.core_host, '_loopback_connection_pid', return_value=42), \
                patch.object(diag.socket, 'create_connection', return_value=client), \
                patch.object(diag.https_trust, 'client_context') as tls:
            tls.return_value.wrap_socket.side_effect = diag.ssl.SSLEOFError()
            result = diag.probe(SimpleNamespace(pid=42), (), bridge, profile, 'atlas.test',
                                True, lambda **kw: None, lambda: None, entry_tls=True)
        self.assertEqual(result['entry_tls']['error'], 'SSLEOFError')
        self.assertEqual(client.sendall.call_count, 1)
        self.assertNotIn(b'Authorization', client.sendall.call_args.args[0])

    def test_pair_order_and_attribution(self):
        routes = [dict(host=SimpleNamespace(pid=p), bridge=None, name=n, protocol='http', front='f')
                  for p, n in [(1, 'alpha'), (2, 'beta')]]
        profile = dict(server='home.test', port=443)
        seen = []
        def check(host, names, bridge, cfg, target, segmented, log, deadline, entry_tls=False):
            self.assertIs(cfg, profile)
            self.assertTrue(segmented)
            log(phase='verify', pid=host.pid)
            if entry_tls:
                return dict(entry_tls=dict(error='SSLEOFError'))
            seen.append((host.pid, target))
            if host.pid == 1 and target == 'chatgpt.com':
                return {'home':{'error':'BadStatusLine','rawStatusLine':'444'}}
            return {'home':{'code':200},'head':{'code':403}}
        with patch.object(diag, 'probe', side_effect=check):
            result = diag.compare_fronts(routes, profile, self.log)
        self.assertEqual(len(seen), 24)
        self.assertEqual(seen[:2], list(reversed(seen[12:14])))
        self.assertIn('ChatGPT 两轮均仅在 alpha', result)
        self.assertIn('裸 444 ×2', result)
        self.assertIn('HTTP 403 ×2', result)
        with patch.object(diag, 'probe', return_value={'home':{'code':407}}) as p:
            result = diag.compare_fronts(routes, profile, self.log)
            self.assertEqual(p.call_count, 3)
            self.assertIn('407', result)

    def test_cancel_reject_and_auth(self):
        d = diag.Diagnostics(self.root)
        s = SimpleNamespace(host=SimpleNamespace(pid=42), _closed=False, connected=True,
            _residential_active=True, _lock=threading.RLock(), _cancel_delays_locked=lambda:None,
            _active_builder=SimpleNamespace(xray=object(),_validated_profile={'type':'http','server':'atlas.test','port':80}),
            _dashboard=SimpleNamespace(jobs={}, draining=False), _atlas_dialers=lambda:{'front':'A'},
            _group_rows=lambda:[], _home_speed_route=lambda groups:('front','A','token'))
        with patch.object(diag, 'probe', side_effect=[{'route':'reject'}, {'route':'home'}, {'home':{'code':407}}]) as p:
            d.start(s)
            d.worker.join(3)
            self.assertFalse(d.active)
            self.assertEqual(p.call_count, 3)
            self.assertIn('407', d.report)
            self.assertIn('规则拒绝', d.report)
        with patch.object(diag, 'probe', side_effect=lambda *args: d.cancel() or {}) as p:
            d.start(s)
            d.worker.join(3)
            self.assertEqual(p.call_count, 1)
            self.assertIn('取消', d.report)
