"""Exercise the built Mac command path with synthetic routes and local HTTP only."""
import base64
from contextlib import ExitStack
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock
from zipfile import ZipFile

ROOT = Path(sys.argv.pop(1)).resolve() / 'Contents/Resources'
sys.path.insert(0, str(ROOT))
import backend
import automation
import dashboard


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        self.send_response(200)
        self.end_headers()
        self.handle_one_request()

    def do_HEAD(self):
        self.send_response(403 if self.path.startswith('/denied') else 204)
        self.end_headers()

    def do_GET(self):
        if self.headers.get('Upgrade') == 'websocket':
            token = self.headers['Sec-WebSocket-Key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
            self.send_response(101)
            self.send_header('Connection', 'Upgrade')
            self.send_header('Upgrade', 'websocket')
            self.send_header('Sec-WebSocket-Accept', base64.b64encode(hashlib.sha1(token.encode()).digest()).decode())
            self.end_headers()
            return
        data = self.server.label.encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Automation(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.servers = {}
        for label in 'ABC':
            server = ThreadingHTTPServer(('127.0.0.1', 0), Proxy)
            server.label = label
            self.servers[label] = server
            threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
            self.stack.callback(server.server_close)
            self.stack.callback(server.shutdown)
        core = backend.Core(self.root, ROOT / 'mihomo', (ROOT / 'mihomo.sha256').read_text().strip(),
                            ROOT / 'check-socket')
        self.client = backend.Client(core, threading.Event(),
                                     backend.Catalog(self.root, ROOT / 'catalog-vault', os.urandom(32)))
        self.stack.callback(self.client.browser.close)
        self.stack.callback(self.client.disconnect)
        self.auto = self.client.automation
        self.a = self.source('AB')
        self.b = self.source('C')
        self.call('activate', subscription=self.a)
        self.stack.enter_context(patch.object(dashboard, 'baseline', return_value=dict(address='origin', status='ok')))
        self.stack.enter_context(patch.object(dashboard, 'probe', return_value=dict(address='exit', status='ok')))
        self.stack.enter_context(patch.object(automation, 'TARGETS', ('http://127.0.0.1:48401/one',
                                                                     'http://127.0.0.1:48402/two')))
        self.call('automation', options=dict(ip=False, speed=False))
        self.auto.allowed = True

    def source(self, names):
        path = self.root / (names + '.yaml')
        path.write_text(json.dumps(dict(proxies=[dict(name=n, type='http', server='127.0.0.1',
                                                       port=self.servers[n].server_port) for n in names],
                                        rules=['MATCH,Switch'], **{'proxy-groups': [
                                            dict(name='Switch', type='select', proxies=list(names))]})))
        return self.call('import', source=str(path), kind='local')['active']

    def call(self, action, **fields):
        self.client.handle(dict(action=action, **fields))
        return self.client.state()

    def finish(self, key):
        job = self.auto.background.thread if key == 'speed' else self.auto.jobs[key][2]
        job.join(timeout=10)
        self.assertFalse(job.is_alive())
        return self.call('status')

    def check(self):
        self.auto.cooldown = self.auto.due = 0
        self.call('status')
        return self.finish('health')

    def test_switching(self):
        self.call('connect')
        self.servers['A'].shutdown()
        self.servers['A'].server_close()
        self.auto.due = 0
        self.assertEqual(self.call('status')['currentNode'], 'A')
        self.assertNotIn('health', self.auto.jobs)
        self.call('automation', options=dict(nodes=True))
        self.assertEqual(self.check()['currentNode'], 'A')
        self.assertTrue(self.auto.review)
        self.assertEqual(self.check()['currentNode'], 'B')
        self.assertGreater(self.auto.cooldown - time.monotonic(), 115)
        self.call('probe', url='http://127.0.0.1:48401/echo', expected='B')
        self.servers['B'].shutdown()
        self.servers['B'].server_close()
        self.check()
        self.assertEqual(self.check()['active'], self.a)
        self.call('automation', options=dict(subscriptions=True))
        self.assertEqual(self.check()['active'], self.a)
        state = self.check()
        self.assertEqual((state['active'], state['currentNode']), (self.b, 'C'))
        self.call('probe', url='http://127.0.0.1:48401/echo', expected='C')
        self.servers['C'].shutdown()
        self.servers['C'].server_close()
        self.check()
        self.assertIn('保留', self.check()['watch'])
        self.assertEqual(self.client.active, self.b)
        self.assertFalse(self.call('automation', options=dict(nodes=False))['automation']['subscriptions'])

    def test_speed_ip_and_invalidation(self):
        self.call('automation', options=dict(speed=True, ip=True))
        self.call('status')
        rows = self.finish('speed')['delays']
        self.assertEqual({r['node'] for r in rows if r['status'] == 'success'}, {'A','B'})
        self.assertFalse(list(self.root.glob('core-*')))
        self.assertTrue(295 < self.auto.cache['A'][0] - time.monotonic() <= 300)
        self.auto.remember([dict(node='A', status='failed')])
        self.assertTrue(55 < self.auto.cache['A'][0] - time.monotonic() <= 60)
        self.call('connect')
        state = self.finish('ip')
        self.assertEqual(state['previous']['address'], 'origin')
        self.assertEqual(state['dashboard']['ip']['address'], 'exit')
        self.assertEqual({r['node'] for r in state['delays']}, {'A', 'B'})
        self.auto.cache['A'] = (0, self.auto.cache['A'][1])
        self.auto.retry = 0
        unblock = threading.Event()
        self.stack.callback(unblock.set)
        with patch.object(automation.DarwinAPI, 'delay', side_effect=lambda *_a, **_k: unblock.wait(5) and 20):
            self.assertEqual(self.call('status', allNodes=True)['speedPending'], ('A',))
            job = self.auto.background
            self.call('select', group='Switch', node='B')
            self.assertTrue(job.stop.is_set())
            unblock.set()
            job.thread.join(2)
        self.assertEqual(self.finish('ip')['previous']['address'], 'exit')
        self.assertEqual([r['node'] for r in self.call('status')['delays']], ['B'])
        state = self.call('disconnect')
        self.assertIsNone(state['previous'])
        self.assertIsNone(state['origin'])
        self.assertFalse(state['dashboard'])

    def test_opening_never_waits_and_seals(self):
        unblock = threading.Event()
        self.stack.callback(unblock.set)
        dashboard.baseline.side_effect = lambda sealed: unblock.wait(8) and dict(status='ok', address='late')
        self.call('automation', options=dict(ip=True))
        state = self.call('connect')
        self.assertEqual(state['origin'], {'status': 'pending'})
        self.assertTrue(dashboard.baseline.call_args.args[0].is_set())
        self.assertEqual(self.finish('ip')['dashboard']['ip']['address'], 'exit')
        self.auto.opening.deadline = time.monotonic() - 1
        self.assertEqual(self.call('status')['origin']['status'], 'timeout')
        unblock.set()
        self.assertIsNone(self.call('disconnect')['origin'])

    def test_auto_front_stability_and_manual_override(self):
        self.auto.remember([dict(node='A', status='success', milliseconds=80),
                            dict(node='B', status='success', milliseconds=21)])
        state = self.call('auto-front', group='Switch')
        self.assertEqual((state['autoFront'], state['autoGroup'], state['currentNode']), (True, 'Switch', 'B'))
        self.call('connect')
        self.auto.remember([dict(node='A', status='success', milliseconds=5)])
        self.assertEqual(self.check()['currentNode'], 'B')
        self.servers['B'].shutdown()
        self.servers['B'].server_close()
        self.assertEqual(self.check()['currentNode'], 'B')
        self.assertTrue(self.auto.review)
        state = self.check()
        self.assertEqual((state['currentNode'], state['autoFront']), ('A', True))
        self.assertGreater(self.auto.cooldown - time.monotonic(), 115)
        state = self.call('select', group='Switch', node='A')
        self.assertFalse(state['autoFront'])
        self.auto.cooldown = self.auto.due = 0
        self.call('status')
        self.assertNotIn('health', self.auto.jobs)

    def test_residential_failover_preserves_policy(self):
        self.call('residential-profile', profile=dict(type='socks5', server='127.0.0.1',
                                                     port=self.servers['C'].server_port))
        self.call('residential', enabled=True, mode='rule', node='B')
        self.call('connect')
        self.auto.remember([dict(node='A', status='success', milliseconds=50),
                            dict(node='B', status='success', milliseconds=110)])
        self.assertEqual(self.call('auto-front')['currentNode'], 'A')
        self.servers['A'].shutdown()
        self.servers['A'].server_close()
        self.assertEqual(self.check()['currentNode'], 'A')
        state = self.check()
        self.assertTrue(state['autoFront'] and state['residentialEnabled'] and state['connected'])
        self.assertEqual((state['currentNode'], state['residentialMode']), ('B', 'rule'))
        self.assertEqual(set(self.client.session.confirmed_policy.atlas_dialers().values()), {'B'})

    def test_auto_front_async_and_scope(self):
        self.assertTrue(self.call('auto-front', mode='global')['pickingFront'])
        self.auto.manual.thread.join(10)
        state = self.call('status')
        self.assertTrue(state['autoFront'])
        self.assertEqual(state['normal'], 'global')
        self.assertEqual(state['front'], self.auto.fastest(['A', 'B']))
        self.assertFalse(self.call('front', node='B')['autoFront'])
        self.call('normal', mode='rule')
        self.call('activate', subscription=self.b)
        self.assertFalse(self.client.state()['delays'])
        self.call('auto-front')
        job = self.auto.manual
        self.call('front', node='C')
        job.thread.join(10)
        state = self.call('status')
        self.assertFalse(state['pickingFront'] or state['autoFront'])

    def test_auto_front_failed_measurement_preserves_manual_route(self):
        self.call('select', group='Switch', node='B')
        self.call('connect')
        self.call('automation', options=dict(ip=True))
        self.finish('ip')
        with patch.object(automation.DarwinAPI, 'delay', side_effect=automation.core_api.ControllerTimeout('slow')):
            self.call('auto-front', group='Switch')
            self.auto.manual.thread.join(5)
            with self.assertRaisesRegex(backend.CoreError, '保留原线路'):
                self.call('status')
        state = self.call('status')
        self.assertEqual(state['currentNode'], 'B')
        self.assertFalse(state['pickingFront'] or state['autoFront'])
        self.assertTrue(state['connected'])

    def test_auto_front_refresh_and_reopen(self):
        self.auto.remember([dict(node='A', status='timeout'), dict(node='B', status='success', milliseconds=32)])
        self.call('auto-front', group='Switch')
        state = self.call('refresh', subscription=self.a)
        self.assertTrue(state['autoFront'])
        records, active, _ = self.client.store.load(backend.normalize_model)
        self.assertEqual(active, self.a)
        self.assertEqual((records[active]['autoGroup'], records[active]['front']), ('Switch', 'B'))
        self.assertFalse(self.call('activate', subscription=self.b)['autoFront'])
        self.assertTrue(self.call('activate', subscription=self.a)['autoFront'])

    def test_home_scope_and_cache_offline(self):
        path = self.root / 'wide.yaml'
        names = list('ABCDEFGH')
        path.write_text(json.dumps(dict(proxies=[dict(name=n, type='http', server='127.0.0.1',
                                                     port=self.servers['A'].server_port) for n in names],
                                        rules=['MATCH,Switch'], **{'proxy-groups': [
                                            dict(name='Switch', type='select', proxies=names[:5])]})))
        self.call('import', source=str(path), kind='local')
        self.call('automation', options=dict(speed=True))
        self.assertEqual(set(self.call('status', group='Switch')['speedPending']), set(names[:5]))
        self.auto.background.thread.join(10)
        self.assertEqual(len(self.call('status', group='Switch')['delays']), 5)
        self.auto.retry = 0
        self.assertEqual(set(self.call('status', allNodes=True)['speedPending']), set(names[5:]))
        self.auto.background.thread.join(10)
        self.assertEqual(len(self.call('status', allNodes=True)['delays']), 8)
        self.assertFalse(self.call('status', networkChanged=True, visible=False)['delays'])

    def test_home_streams_before_slowest_and_refreshes(self):
        self.call('connect')
        self.call('automation', options=dict(speed=True))
        unblock = threading.Event()
        self.stack.callback(unblock.set)
        def measure(name, *args, **kwargs):
            if name == 'B':
                unblock.wait(5)
            return 40
        with patch.object(automation.DarwinAPI, 'delay', side_effect=measure):
            self.assertFalse(self.call('status', visible=False)['speedPending'])
            state = self.call('status', group='Switch')
            self.assertEqual(set(state['speedPending']), {'A', 'B'})
            self.assertEqual(state['speedTotal'], 0)
            deadline = time.monotonic() + 2
            while self.auto.background.rows.empty() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual([r['node'] for r in self.call('status')['delays']], ['A'])
            unblock.set()
            self.assertEqual(len(self.finish('speed')['delays']), 2)
            self.assertFalse(self.call('status', group='Switch')['speedPending'])
            self.auto.retry = 0
            state = self.call('status', networkChanged=True, allNodes=True)
            self.assertEqual(set(state['speedPending']), {'A', 'B'})
            self.finish('speed')

    def test_ip_attribution_requires_exact_socket(self):
        tunnel = Mock(port=17000)
        tunnel.sock.getsockname.return_value = ('127.0.0.1', 18123)
        meta = dict(sourceIP='127.0.0.1', sourcePort='18123', inboundPort=17000,
                    host=dashboard.IP_HOST, destinationPort='443')
        unrelated = dict(metadata=dict(meta, sourcePort='18124'), chains=['home'])
        snapshot = tunnel.core.api.connections
        def resolve():
            return dashboard._exit_path(tunnel, {'home': '香港'}, {'香港'})
        snapshot.return_value = {'connections': [unrelated, dict(metadata=meta, chains=['DIRECT'])]}
        self.assertEqual(resolve(), dict(direct=True))
        snapshot.side_effect = [{'connections': [unrelated]}, {'connections': [
            unrelated, dict(metadata=meta, chains=['home'])]}]
        self.assertEqual(resolve(), dict(residential=True, viaNode='香港'))
        snapshot.side_effect = OSError
        self.assertEqual(resolve(), {})

    def test_first_residential_exit_survives_unrelated_group_churn(self):
        self.call('automation', options=dict(ip=True))
        self.call('residential-profile', profile=dict(type='socks5', server='127.0.0.1',
                                                     port=self.servers['C'].server_port))
        self.call('residential', enabled=True, mode='rule', node='A')
        unblock = threading.Event()
        self.stack.callback(unblock.set)
        def pending(*args):
            unblock.wait(8)
            return dict(address='residential-exit', residential=True, status='ok')
        dashboard.probe.side_effect = pending
        self.call('connect')
        job = self.auto.jobs['ip'][2]
        initial = dict(self.client.live)
        def changed(name):
            live = dict(initial, Auto={'now': name})
            with patch.object(self.client.core, 'verify_runtime', return_value=live):
                return self.call('status')
        for name in 'BABA':
            self.assertTrue(changed(name)['ipPending'])
            self.assertIs(self.auto.jobs['ip'][2], job)
        unblock.set()
        job.join(5)
        for name in 'ABAB':
            state = changed(name)
            self.assertFalse(state['ipPending'])
            self.assertEqual(state['dashboard']['ip']['address'], 'residential-exit')
        dashboard.baseline.assert_called_once()
        dashboard.probe.assert_called_once()
        dashboard.probe.side_effect = None
        self.call('front', node='B')
        self.assertEqual(self.finish('ip')['dashboard']['ip']['address'], 'exit')
        self.assertEqual(dashboard.probe.call_count, 2)
        self.call('status', networkChanged=True)
        if 'ip' in self.auto.jobs:
            self.finish('ip')
        self.assertEqual(dashboard.probe.call_count, 3)

    def test_ip_events_and_rotation(self):
        self.call('automation', options=dict(ip=True))
        self.assertTrue(self.call('connect')['ipPending'])
        self.finish('ip')
        dashboard.baseline.assert_called_once()
        for action, fields in [('select', dict(group='Switch', node='A')),
                               ('normal', dict(mode='global', node='B')),
                               ('normal', dict(mode='rule')),
                               ('activate', dict(subscription=self.b))]:
            count = dashboard.probe.call_count
            state = self.call(action, **fields)
            self.assertTrue(state['ipPending'])
            self.assertNotIn('ip', state['dashboard'])
            self.assertEqual(self.finish('ip')['previous']['address'], 'exit')
            self.assertEqual(dashboard.probe.call_count, count + 1)
        dashboard.probe.return_value = dict(address='rotated', status='ok')
        self.assertGreater(self.auto.ip_due - time.monotonic(), 55)
        self.auto.ip_due = 0
        state = self.call('status', visible=False)
        if state['ipPending']:
            state = self.finish('ip')
        self.assertEqual(state['dashboard']['ip']['address'], 'rotated')
        self.assertEqual(state['previous']['address'], 'exit')
        dashboard.probe.return_value = dict(address='new-network', status='ok')
        state = self.call('status', networkChanged=True, visible=False)
        if state['ipPending']:
            state = self.finish('ip')
        self.assertEqual(state['previous']['address'], 'rotated')
        self.assertEqual(state['dashboard']['ip']['address'], 'new-network')
        self.assertEqual(state['origin']['address'], 'origin')
        dashboard.probe.return_value = dict(address='manual', status='ok')
        self.call('dashboard', key='ip')
        state = self.finish('ip')
        self.assertEqual(state['previous']['address'], 'new-network')
        self.assertEqual(state['dashboard']['ip']['address'], 'manual')
        dashboard.baseline.assert_called_once()

    def test_ip_retries_and_disabled(self):
        self.call('automation', options=dict(ip=True))
        dashboard.baseline.side_effect = OSError
        self.call('connect')
        self.assertTrue(self.finish('ip')['connected'])
        dashboard.probe.return_value = dict(status='timeout')
        for seconds in (5, 15, 60):
            self.auto.ip_due = 0
            state = self.call('status')
            if state['ipPending']:
                state = self.finish('ip')
            self.assertEqual(state['dashboard']['ip']['status'], 'timeout')
            self.assertAlmostEqual(self.auto.ip_due - time.monotonic(), seconds, delta=1)
        dashboard.probe.return_value = dict(address='recovered', status='ok')
        self.auto.ip_due = 0
        state = self.call('status')
        if state['ipPending']:
            state = self.finish('ip')
        self.assertEqual(state['previous']['address'], 'exit')
        self.assertEqual(state['dashboard']['ip']['address'], 'recovered')
        state = self.call('automation', options=dict(ip=False))
        self.assertIsNone(state['origin'])
        self.assertIsNone(state['previous'])
        self.assertNotIn('ip', state['dashboard'])
        dashboard.probe.reset_mock()
        self.call('status', networkChanged=True)
        self.call('select', group='Switch', node='B')
        self.call('disconnect')
        self.call('connect')
        dashboard.probe.assert_not_called()
        dashboard.baseline.assert_called_once()

    def test_ip_discard_late_results(self):
        started, unblock = threading.Event(), threading.Event()
        self.stack.callback(unblock.set)
        def slow(*_):
            started.set()
            unblock.wait(10)
            return dict(address='stale', status='ok')
        dashboard.probe.side_effect = slow
        self.call('automation', options=dict(ip=True))
        self.call('connect')
        self.assertTrue(started.wait(2))
        old = self.auto.jobs['ip'][2]
        self.call('automation', options=dict(nodes=False))
        self.assertIs(self.auto.jobs['ip'][2], old)
        dashboard.probe.side_effect = None
        self.call('select', group='Switch', node='B')
        self.finish('ip')
        unblock.set()
        old.join(2)
        self.assertEqual(self.call('status')['dashboard']['ip']['address'], 'exit')
        with patch.object(self.client.core, 'verify_runtime', return_value={
                **self.client.live, 'other': {'now': 'A'}}):
            dashboard.probe.return_value = dict(address='automatic', status='ok')
            state = self.call('status')
            if state['ipPending']:
                state = self.finish('ip')
            self.assertEqual(state['previous']['address'], 'exit')
            self.assertEqual(state['dashboard']['ip']['address'], 'automatic')

    def test_quick_and_all(self):
        url = 'http://127.0.0.1:48401/check'
        for action, expected in [('quick-speed', ['B']), ('measure-all', ['A', 'B'])]:
            self.assertEqual(self.call(action, nodes=['B'], url=url)['speedTotal'], len(expected))
            self.auto.manual.thread.join(10)
            state = self.call('status')
            self.assertFalse(state['speedTotal'])
            self.assertEqual(sorted(r['node'] for r in state['delays']), expected)
        self.assertFalse(list(self.root.glob('core-*')))

    def test_duplicate_and_favorites(self):
        self.call('favorite', node='B')
        self.call('select', group='Switch', node='B')
        self.call('rename', subscription=self.a, title='Office')
        self.call('activate', subscription=self.b)
        self.assertEqual(self.source('AB'), self.b)
        state = self.call('activate', subscription=self.a)
        self.assertEqual(state['favorites'], ['B'])
        self.assertEqual(state['currentNode'], 'B')
        self.assertEqual(state['subscriptions'][0]['title'], 'Office')

    def test_diagnostics_and_log(self):
        self.call('connect')
        def probe(kind, url):
            return self.call('diagnose', key=kind, url=url)['diagnosis'][kind]
        row = probe('http', 'http://127.0.0.1:48401/denied?token=fictional-secret')
        self.assertEqual((row['phase'], row['http']), ('HEAD', 403))
        self.assertEqual(probe('ws','ws://127.0.0.1:48401/')['status'], 'ok')
        self.assertEqual(probe('http','http://user:password@example.test/')['phase'], 'URL')
        self.assertEqual(probe('http','https://127.0.0.1:48401/')['phase'], 'TLS')
        with patch.object(dashboard, 'diagnose', return_value=dict(phase='TLS', status='timeout')) as request:
            results = self.call('diagnose', key='six')['diagnosis']
            self.assertEqual(request.call_count, 6)
            self.assertTrue({'chatgpt','claude','gemini','youtube','cloudflare','example'} <= set(results))
        self.assertEqual(self.client.state()['currentNode'], 'A')
        with ZipFile(self.call('export')['report']) as report:
            data = b''.join(report.read(name) for name in report.namelist())
            self.assertIn(b'HEAD', data)
            for secret in (b'fictional-secret', b'password', b'Cookie', b'Authorization'):
                self.assertNotIn(secret, data)

    def test_migration_command(self):
        folder = self.root / 'browser-switch'
        folder.mkdir()
        (folder / 'residential.json').write_text(json.dumps(dict(type='http', server='127.0.0.1', port=9000)))
        self.call('legacy-preview', directory=str(folder))
        with patch.object(backend.recovery, 'legacy_stopped', return_value=False), self.assertRaises(backend.CoreError):
            self.call('legacy-apply', confirmed=True)
        with patch.object(backend.recovery, 'legacy_stopped', return_value=True):
            state = self.call('legacy-apply', confirmed=True)
            self.assertTrue(state['canUndo'])
            self.assertEqual(state['residential']['port'], 9000)
            self.assertIsNone(self.call('legacy-undo', confirmed=True)['residential'])


if __name__ == '__main__':
    unittest.main()
