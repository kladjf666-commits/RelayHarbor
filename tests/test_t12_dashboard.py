"""Offline fixtures only. No network other than a test loopback listener."""
import concurrent.futures
import io
import json
import os
from pathlib import Path
import socket
import ssl
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

import test_t07 as fixture
import test_t06 as tls
import dashboard_probe as dash


class Homepage(fixture.T07Fixture):
    def test_controller_evidence_is_for_exact_tunnel_and_never_returns_log_text(self):
        api = MagicMock()
        def classify(*messages):
            stream = io.BytesIO(b''.join(
                json.dumps(dict(type='info', payload=m)).encode() + b'\n' for m in messages))
            api._exchange.side_effect = lambda *args, **kwargs: args[-1](stream)
            return dash.core_api.CoreAPI.probe_route(
                api, 32123, 'site.test', ('__rh_home_front',), threading.Event())
        line = '[TCP] 127.0.0.1:32123 --> site.test:443 match DomainSuffix(site.test) using '
        other = [line.replace('32123', '32124') + 'REJECT',
                 line.replace('site.test', 'sitextest') + 'REJECT',
                 line.replace(':443 ', ':8443 ') + 'REJECT',
                 line.replace('TCP', 'UDP') + 'REJECT']
        self.assertIsNone(classify(*other))
        self.assertIsNone(classify(line + 'private proxy name'))
        self.assertEqual(classify(*other, line + '__rh_home_front'), 'home')
        self.assertEqual(classify(line + 'REJECT-DROP'), 'reject')
        self.assertEqual(classify(line + 'REJECT'), 'reject')
        self.assertEqual(classify(line + 'DIRECT'), 'direct')
        self.assertIsNone(classify(line + 'REJECT[something]'))

    def test_rule_evidence_cannot_replace_a_real_http_response(self):
        with tempfile.TemporaryDirectory() as root:
            trace = dash._ResidentialTrace(root)
            trace.monitor = MagicMock()
            trace.monitor.is_alive.return_value = False
            trace.decision = 'reject'
            outcome = {'status':'tls_closed'}
            trace.finish(outcome)
            self.assertEqual(outcome, {'status':'rule_reject', 'route':'reject'})
            reply = {'status':'limited', 'http':403}
            trace.finish(reply)
            self.assertEqual(reply, {'status':'limited', 'http':403})

    def test_residential_batch_uses_one_worker_and_cancels_on_route_change(self):
        worker = dash.Dashboard(threading.RLock())
        route = (1234, 77)
        threads, calls = [], []
        def probe(key, *args, **kwargs):
            calls.append(key)
            if key == 'claude':
                raise TimeoutError()
            return {'status': 'ok'}
        with patch.object(threading.Thread, 'start', lambda t: threads.append(t.run)), \
                patch.object(dash, 'probe', side_effect=probe):
            worker.start('all', route, identify=lambda *_: 'A')
            worker.start('ip', route, identify=lambda *_: 'A')
            self.assertEqual(len(threads), 1)
            with patch.object(dash.time, 'monotonic', return_value=10**12):
                self.assertTrue(worker.snapshot(route)['youtube']['queued'])
            threads.pop()()
            self.assertEqual(calls, [*dash.SITES, 'ip'])
            self.assertEqual(worker.snapshot(route)['claude'], {'status': 'timeout'})
            worker.start('all', route, identify=lambda *_: 'A')
            worker.snapshot(None)
            threads.pop()()
            self.assertEqual(calls, [*dash.SITES, 'ip'])
            worker.start('all', route)
            self.assertEqual(len(threads), 4)

    def test_disconnect_phase_does_not_assume_home_accepted_connect(self):
        with tempfile.TemporaryDirectory() as root:
            log = Path(root) / 'core.log'
            log.touch()
            trace = dash._ResidentialTrace(root)
            trace.source = '127.0.0.1:53000 --> site.test:443 '
            for phase in ('local', 'tls', 'http'):
                trace.phase = phase
                self.assertEqual(trace.classify('closed'), phase + '_closed')
            log.write_text('dial __rh_home_front ' + trace.source + 'error: EOF\n', encoding='utf8')
            self.assertEqual(trace.classify('closed'), 'http_closed')
            trace.phase = 'tls'
            self.assertEqual(trace.classify('closed'), 'proxy_closed')

    def test_residential_errors_are_scoped_to_new_matching_tunnel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'core.log'
            line = 'dial __rh_home_front (match Match/) 127.0.0.1:1010 --> a.test:443 error: '
            path.write_text(line + '407\n', encoding='utf8')
            trace = dash._ResidentialTrace(tmp)
            trace.source = '127.0.0.1:1010 --> a.test:443 '
            with path.open('a', encoding='utf8') as out:
                out.write(line.replace('1010', '2020') + '407\n')
                out.write(line.replace('a.test', 'b.test') + '407\n')
            self.assertEqual(trace.classify('closed'), 'closed')
            with path.open('a', encoding='utf8') as out:
                out.write(line + 'tls: failed to verify certificate: x509: unknown authority\n')
            self.assertEqual(trace.classify('closed'), 'proxy_cert')
            for error, status in [('malformed HTTP response: private', 'proxy_response'),
                                  ('first record does not look like a TLS handshake', 'proxy_protocol'),
                                  ('connection closed', 'proxy_closed'),
                                  ('read tcp: i/o timeout', 'proxy_timeout'),
                                  ('connection refused', 'proxy_refused'),
                                  ('no such host', 'proxy_dns')]:
                with path.open('a', encoding='utf8') as out:
                    out.write(line.replace('__rh_home_front','__rh_home_rule_0') + error + '\n')
                    out.write(line.replace('__rh_home_front','DIRECT') + 'dns resolve failed\n')
                self.assertEqual(trace.classify('closed'), status)

    def test_platform_route_is_verified_per_live_tunnel(self):
        worker = dash.Dashboard(threading.RLock())
        with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), \
                patch.object(dash, '_ViaCore') as proxy, \
                patch.object(threading.Thread, 'start', threading.Thread.run):
            client = proxy.return_value
            client.sock.getsockname.return_value = ('127.0.0.1', 43210)
            client.getresponse.return_value.__enter__.return_value.status = 200
            def identify(port, domain):
                return 'private-node' if port == 43210 and domain == dash.SITES['youtube'] else False
            worker.start('all', (1, 42), identify)
            data = worker.snapshot((1, 42))
            self.assertTrue(data['youtube']['residential'])
            self.assertFalse(data['chatgpt']['residential'])
            self.assertNotIn('private-node', str(data))

    def test_link_validation_and_error_privacy(self):
        for kind, url in [('http', 'ws://example.test/'), ('ws', 'https://example.test'),
                          ('ws', 'wss://test:0'), ('http', 'http://test:65536'),
                          ('ws', 'wss://user:secret@example.test'), ('http', 'http://test/#secret'),
                          ('http', 'http://test/\r\nheader')]:
            self.assertEqual(dash.test_link(kind, url, None, None), {'status': 'invalid'})
        self.assertEqual(dash._endpoint('ws', 'wss://example.test:8443/x?a=b'),
                         (True, 'example.test', 8443, 'example.test:8443', '/x?a=b'))
        worker = dash.Dashboard(threading.RLock())
        expired = ssl.SSLCertVerificationError('private')
        expired.verify_code = 10
        with patch.object(threading.Thread, 'start', threading.Thread.run):
            for exc, status in [(expired, 'expired'), (ssl.SSLEOFError(), 'closed'),
                                (ssl.SSLError(), 'tls'), (TimeoutError(), 'timeout'),
                                (ConnectionResetError(), 'closed')]:
                with patch.object(dash, 'test_link', side_effect=exc):
                    worker.start('ws', (1, 2), url='wss://example.test/?secret')
                    self.assertEqual(worker.snapshot((1, 2)), {'ws': {'status': status}})

    def test_manual_only_and_route_reset(self):
        session, _, _ = self.prepared()
        calls = []
        def fake(key, port, pid):
            calls.append(key)
            return {'status': 'ok', 'ms': 23}
        with patch.object(dash, 'probe', fake), patch.object(threading.Thread, 'start', threading.Thread.run):
            session.handle({'action': 'dashboard_probe', 'target': 'ip'})
            session.connect(0)
            session.read()
            session.handle({'action': 'dashboard_probe', 'target': 'https://example.invalid'})
            self.assertEqual(calls, [])
            out = session.handle({'action': 'dashboard_probe', 'target': 'all'})
            self.assertEqual(set(calls), {'gemini', 'claude', 'chatgpt', 'youtube'})
            self.assertNotIn('ip', out['dashboard'])
            self.assertEqual(session.handle({'action': 'dashboard_probe', 'target': 'ip'})['dashboard']['ip']['ms'], 23)
            self.assertFalse(session.set_mode('direct')['dashboard'])
            self.assertFalse(session.disconnect()['dashboard'])

    def test_stale_worker_cannot_repopulate_results(self):
        worker = dash.Dashboard(threading.RLock())
        queue = []
        route = (1234, 5678)
        with patch.object(threading.Thread, 'start', lambda t: queue.append(t.run)):
            worker.start('ip', route)
            worker.start('ip', route)
            self.assertEqual(len(queue), 1)
            self.assertFalse(worker.snapshot(None))
            with patch.object(dash, 'probe', return_value={'address': 'discard'}):
                queue.pop()()
            self.assertFalse(worker.snapshot(route))
            worker.start('claude', route)
            with patch.object(dash, 'probe', side_effect=TimeoutError('secret')):
                queue.pop()()
            self.assertEqual(worker.snapshot(route), {'claude': {'status': 'timeout'}})

    def test_http_status_and_no_body_for_sites(self):
        with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), patch.object(dash, '_ViaCore') as proxy:
            http = proxy.return_value
            response = http.getresponse.return_value.__enter__.return_value
            for code, status in [(200, 'ok'), (302, 'redirect'), (403, 'limited'), (429, 'limited'), (503, 'response')]:
                response.status = code
                self.assertEqual(dash.probe('youtube', 1, 42)['status'], status)
            self.assertEqual(http.request.call_args.args[:2], ('HEAD', '/'))
            response.read.assert_not_called()
            with self.assertRaises(ConnectionError):
                dash.probe('youtube', 1, 41)
            with self.assertRaises(KeyError):
                dash.probe('http://bad.invalid', 1, 42)

    @staticmethod
    def ip_connection(code, body=b''):
        conn = MagicMock()
        res = conn.getresponse.return_value.__enter__.return_value
        res.status = code
        res.getheader.return_value = 'identity'
        res.read.return_value = body
        return conn

    def test_ip_quota_retries_once_over_verified_home_and_maps_backup_fields(self):
        first = self.ip_connection(429)
        second = self.ip_connection(200, json.dumps(dict(
            success=True, ip='1.1.1.1', country_code='AU', city='Sydney', latitude=-33.87,
            longitude=151.21, connection=dict(org='Example'), timezone=dict(id='Australia/Sydney')
        )).encode())
        identify = MagicMock(return_value='front-A')
        with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), \
                patch.object(dash, '_ViaCore', side_effect=[first, second]) as via:
            result = dash.probe('ip', 1234, 42, identify, MagicMock())
        self.assertEqual([c.args for c in via.call_args_list],
                         [(1234, 42, 'ipinfo.io'), (1234, 42, 'ipwho.is')])
        self.assertEqual([c.args[1] for c in identify.call_args_list], ['ipinfo.io', 'ipwho.is'])
        self.assertEqual(second.request.call_args.args, ('GET', '/'))
        self.assertEqual(result['ipSource'], 'ipwho.is')
        self.assertEqual(result['homeTarget'], 'front-A')
        self.assertTrue(result['residential'])
        self.assertEqual(result['coords'], [-33.9, 151.2])
        self.assertEqual(result['location'], 'AU · Sydney')
        self.assertEqual(result['organization'], 'Example')
        self.assertEqual(result['timezone'], 'Australia/Sydney')
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_ip_fallback_checks_owner_and_residential_target_again(self):
        for other in (False, 'front-B'):
            second = self.ip_connection(200)
            with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), \
                    patch.object(dash, '_ViaCore', side_effect=[self.ip_connection(429), second]):
                result = dash.probe('ip', 1234, 42, MagicMock(side_effect=['front-A', other]), MagicMock())
            self.assertEqual(result['status'], 'ip_route_changed')
            second.request.assert_not_called()
            self.assertNotIn('address', result)
        with patch.object(dash.core_host, '_loopback_listener_pid', side_effect=[42, 43]), \
                patch.object(dash, '_ViaCore', return_value=self.ip_connection(429)) as via:
            with self.assertRaises(ConnectionError):
                dash.probe('ip', 1234, 42)
            self.assertEqual(via.call_count, 1)

    def test_ip_fallback_only_for_429_and_never_recursive(self):
        for code, expected in [(200, 'ip_invalid'), (403, 'ip_http'), (302, 'ip_http'),
                               (503, 'ip_http'), (429, 'ip_rate_limit')]:
            with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), \
                    patch.object(dash, '_ViaCore', return_value=self.ip_connection(code)) as via:
                result = dash.probe('ip', 1234, 42)
                self.assertEqual(result['status'], expected)
                self.assertEqual(result['http'], code)
                self.assertEqual(via.call_count, 2 if code == 429 else 1)
        with patch.object(dash.core_host, '_loopback_listener_pid', return_value=42), \
                patch.object(dash, '_ViaCore', return_value=self.ip_connection(429)) as via:
            self.assertEqual(dash.probe('ip', 1234, 42, lambda *_: False, MagicMock())['status'], 'ip_rate_limit')
            self.assertEqual(via.call_count, 1)
        for body in (b'{"ip":"1.1.1.1","success":false}', b'{"ip":"10.0.0.1","success":true}'):
            with self.assertRaises(ValueError):
                dash.parse_ip(body, backup=True)

    def test_parse_response(self):
        for data in (b'{"ip":"127.0.0.1"}', b'{"ip":"::1"}', b'[]', b'{}', b'x'*8193):
            with self.assertRaises(ValueError):
                dash.parse_ip(data)
        item = dash.parse_ip(b'{"ip":"2606:4700:4700::1111","org":"<script>","city":"City"}')
        self.assertEqual((item['version'], item['organization'], item['location']), ('IPv6', '', 'City'))

    @unittest.skipUnless(os.name == 'nt', 'Windows owner table')
    def test_real_loopback_connect_tls_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as server:
            ca, key = Path(tmp)/'cert', Path(tmp)/'key'
            ca.write_text(tls.GOOD_CERT, encoding='ascii')
            key.write_text(tls.GOOD_KEY, encoding='ascii')
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(ca, key)
            client = ssl.create_default_context(cafile=str(ca))
            server.bind(('127.0.0.1', 0))
            server.settimeout(5)
            server.listen()
            port = server.getsockname()[1]

            def request(sock):
                data = b''
                while not data.endswith(b'\r\n\r\n'):
                    block = sock.recv(1024)
                    if not block or len(data) > 4096:
                        raise ValueError()
                    data += block
                return data

            def accept():
                peer, _ = server.accept()
                with peer:
                    peer.settimeout(4)
                    self.assertTrue(request(peer).startswith(b'CONNECT 127.0.0.1:443 '))
                    peer.sendall(b'HTTP/1.1 200 OK\r\n\r\n')
                    with context.wrap_socket(peer, server_side=True) as secured:
                        self.assertTrue(request(secured).startswith(b'GET /json '))
                        secured.sendall(b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n{"ip":"1.1.1.1"}')

            with concurrent.futures.ThreadPoolExecutor(1) as pool, patch.object(dash, 'IP_HOST', '127.0.0.1'), \
                    patch.object(ssl, 'create_default_context', return_value=client):
                task = pool.submit(accept)
                self.assertEqual(dash.probe('ip', port, os.getpid())['address'], '1.1.1.1')
                task.result(6)
