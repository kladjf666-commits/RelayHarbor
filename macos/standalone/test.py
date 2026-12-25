"""Offline standalone acceptance. All paths, listeners and upstreams are temporary."""

from contextlib import contextmanager
import fixtures
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import os
from pathlib import Path
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace


APP = Path(sys.argv.pop(1)).resolve()
RESOURCES = APP / 'Contents' / 'Resources'
EXECUTABLE = APP / 'Contents' / 'MacOS' / 'RelayHarbor'
PYTHON = '/usr/bin/python3'


class TestNode(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_CONNECT(self):
        self.send_response(200, 'Connection established')
        self.end_headers()
        # Handle a single tunneled HTTP request locally, with no DNS or forwarding.
        self.handle_one_request()

    def do_HEAD(self):
        if getattr(self.server, 'hold', False):
            self.do_GET()
        else:
            self.send_response(204)
            self.end_headers()

    def do_GET(self):
        if self.server.offline:
            self.close_connection = True
            return
        if getattr(self.server, 'hold', False):
            self.server.ready.set()
            try:
                self.connection.recv(1)
            except ConnectionResetError:
                pass
            finally:
                self.server.ended.set()
            return
        body = self.server.marker.encode()
        with self.server.counter_lock:
            self.server.hits += 1
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def test_node(marker):
    server = ThreadingHTTPServer(('127.0.0.1', 0), TestNode)
    server.marker = marker
    server.hits = 0
    server.offline = False
    server.counter_lock = threading.Lock()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class TestFront(TestNode):
    def do_CONNECT(self):
        if self.server.offline:
            self.send_error(502)
            return
        if self.path not in (f'127.0.0.1:{self.server.destination.server_port}',
                             f'home.test:{self.server.destination.server_port}'):
            if hasattr(self.server, 'page'):
                self.send_response(200)
                self.end_headers()
                return fixtures.relay_page(self.connection, self.server)
            super().do_CONNECT()
            return
        with self.server.counter_lock:
            self.server.tunnels += 1
        with socket.create_connection(('127.0.0.1', self.server.destination.server_port), timeout=2) as upstream:
            self.send_response(200, 'Connection established')
            self.end_headers()
            sockets = [self.connection, upstream]
            while True:
                readable, _, _ = select.select(sockets, [], [], 3)
                if not readable:
                    return
                for source in readable:
                    try:
                        chunk = source.recv(32768)
                    except ConnectionResetError:
                        return
                    if not chunk:
                        return
                    target = upstream if source is self.connection else self.connection
                    try:
                        target.sendall(chunk)
                    except OSError:
                        return


@contextmanager
def front_node(marker, destination):
    server = ThreadingHTTPServer(('127.0.0.1', 0), TestFront)
    server.marker = marker
    server.destination = destination
    server.hits = 0
    server.tunnels = 0
    server.offline = False
    server.counter_lock = threading.Lock()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def proxy_body(port, url):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        connection.request('GET', url)
        with connection.getresponse() as response:
            return response.status, response.read()
    finally:
        connection.close()


def fixture(path, a, b, *, first='A'):
    path.write_text(json.dumps({
        'mixed-port': 1,
        'allow-lan': True,
        'external-controller': '0.0.0.0:2',
        'proxies': [{'name': name, 'type': 'http', 'server': '127.0.0.1', 'port': upstream.server_port}
                    for name, upstream in (('A', a), ('B', b))],
        'proxy-groups': [{'name': 'Switch', 'type': 'select',
                          'proxies': [first, 'B' if first == 'A' else 'A']}],
        'rules': ['MATCH,Switch']
    }), encoding='utf-8')


def await_condition(predicate):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.03)
    raise AssertionError('Resources were not released')


def open_port(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.2):
            return True
    except OSError:
        return False


class Backend:
    def __init__(self, root, digest=None, executable=None, trust=False, ip_fixture=False):
        self.root = root
        if digest is None:
            digest = (RESOURCES / 'mihomo.sha256').read_text().strip()
        command = [PYTHON, '-I', '-B', '-S']
        if trust:
            # Add our ephemeral CA to this isolated test process and its Mihomo
            # payload only. Neither production code nor system trust is modified.
            command += ['-c', """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
import backend
use_fixture = sys.argv.pop(1)
backend.CHECK_URL = 'https://page.test/generate_204'
ca = (Path(sys.argv[1]).parent / 'ca.pem').read_text()
import ssl
fetcher = backend.subscription_fetch.SubscriptionFetcher
backend.subscription_fetch.SubscriptionFetcher = lambda: fetcher(context=ssl.create_default_context(cadata=ca))
load = backend.DarwinAPI.load_config
def with_ca(self, payload, **kwargs):
    return load(self, dict(payload, tls={'custom-certifactes': [ca]}), **kwargs)
backend.DarwinAPI.load_config = with_ca
if use_fixture == 'True':
    backend.dashboard.IP_HOST = 'page.test'
    backend.dashboard.baseline = lambda sealed: dict(status='ok', address='origin')
    context = ssl.create_default_context(cadata=ca)
    ssl.create_default_context = lambda: context
    initialize = backend.automation.Automation.__init__
    def local_ip(self, client):
        initialize(self, client)
        self.options.update(speed=False, ip=True)
        self.allowed = True
    backend.automation.Automation.__init__ = local_ip
backend.main()
""", str(RESOURCES), str(ip_fixture)]
        else:
            command.append(str(RESOURCES / 'backend.py'))
        self.process = subprocess.Popen(
            command + [str(root),
             str(executable or (RESOURCES / 'mihomo')), digest, str(RESOURCES / 'check-socket'),
             str(RESOURCES / 'catalog-vault'), str(root.parent / '.fixture-key')],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.next_id = 0
        self.initial = self.response()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=13)
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()
            self.process.stdout.close()
            self.process.stderr.close()

    def response(self):
        assert select.select([self.process.stdout], [], [], 15)[0], 'No backend response'
        line = self.process.stdout.readline()
        assert line, 'Backend exited before responding'
        return json.loads(line)

    def send(self, action, **fields):
        self.next_id += 1
        self.process.stdin.write(json.dumps(dict(fields, action=action, id=self.next_id)).encode() + b'\n')
        self.process.stdin.flush()
        return self.next_id

    def call(self, action, *, error=None, **fields):
        identifier = self.send(action, **fields)
        reply = self.response()
        assert reply['id'] == identifier, reply
        if error:
            assert reply['error'] and error in reply['error'], reply
        else:
            assert reply['error'] is None, reply['error']
        return reply['state']

    def speed(self, action, **fields):
        state = self.call(action, **fields)
        assert state['speedTotal'] > 0
        deadline = time.monotonic() + 12
        while state['speedTotal']:
            assert time.monotonic() < deadline
            time.sleep(.05)
            state = self.call('status')
        return state

    def child_pid(self):
        (directory,) = self.root.glob('core-*')
        listing = subprocess.check_output(['ps', '-axww', '-o', 'pid=,command='], text=True)
        (line,) = [row for row in listing.splitlines() if ' -d ' + str(directory) + ' -f ' in row]
        return int(line.split(maxsplit=1)[0])


class Standalone(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='relayharbor-acceptance-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        (self.base / '.fixture-key').write_bytes(os.urandom(32))

    def check_released(self, backend, port):
        await_condition(lambda: not open_port(port) and not list(backend.root.glob('core-*')))

    def test_a_b_a_path_failure_and_restore(self):
        root = self.base / 'state'
        before = subprocess.check_output(['/usr/sbin/scutil', '--proxy'])
        with (test_node('mock-A') as a, test_node('mock-B') as b, test_node('DIRECT') as direct,
              Backend(root) as client):
            path = self.base / 'round-trip.yaml'
            fixture(path, a, b)
            client.call('import', source=str(path), kind='local')
            state = client.call('connect')
            url = f'http://127.0.0.1:{direct.server_port}/proof'
            self.assertTrue(state['connected'])
            self.assertTrue(client.call('probe', url=url, expected='mock-A')['probe'])
            self.assertEqual(client.call('select', group='Switch', node='B')['groups'][0]['now'], 'B')
            self.assertFalse(client.call('probe', url=url, expected='mock-A', error='与预期不符')['probe'])
            self.assertTrue(client.call('probe', url=url, expected='mock-B')['probe'])
            client.call('select', group='Switch', node='A')
            self.assertTrue(client.call('probe', url=url, expected='mock-A')['probe'])
            a.offline = True
            client.call('probe', url=url, expected='mock-A', error='回环请求失败')
            self.assertEqual((a.hits, b.hits, direct.hits), (2, 2, 0))
            a.offline = False
            client.call('disconnect')
            self.check_released(client, state['port'])
        self.assertEqual(subprocess.check_output(['/usr/sbin/scutil', '--proxy']), before)

    def test_managed_port_conflict_duplicate_backend_and_crash(self):
        with (test_node('A') as a, test_node('B') as occupied,
              Backend(self.base / 'state') as client):
            path = self.base / 'crash.yaml'
            fixture(path, a, occupied)
            client.call('import', source=str(path), kind='local')
            client.call('connect', port=occupied.server_port, error='已被占用')
            self.assertEqual(occupied.hits, 0)
            with Backend(client.root) as duplicate:
                self.assertIn('已有一个', duplicate.initial['error'])
            port = client.call('connect')['port']
            client.call('connect', error='处于断开状态')
            child = client.child_pid()
            subprocess.run(['kill', '-KILL', str(child)], check=True, timeout=2)
            stopped = client.call('status', error='内核已退出')
            self.assertFalse(stopped['connected'])
            self.check_released(client, port)
            port = client.call('connect', port=port)['port']
            client.process.kill()  # Abrupt backend death, not an orderly disconnect.
            client.process.wait(timeout=3)
            self.check_released(client, port)

    def test_dangerous_import_and_refresh_rollback(self):
        with (test_node('A') as a, test_node('B') as b, test_node('DIRECT') as direct,
              Backend(self.base / 'state') as client):
            path = self.base / 'refresh.yaml'
            fixture(path, a, b)
            active = client.call('import', source=str(path), kind='local')['active']
            port = client.call('connect')['port']
            client.call('select', group='Switch', node='B')
            url = f'http://127.0.0.1:{direct.server_port}/check'
            for unsafe in (
                    {'script': {'code': 'bad'}},
                    {'tun': {'enable': True}},
                    {'secret': 'never-allowed'},
                    {'listeners': [{'name': 'other', 'type': 'socks', 'port': direct.server_port}]},
                    {'proxy-providers': {'ex': {'type': 'http', 'url': url}}},
                    {'dns': {'enable': True, 'listen': '0.0.0.0:53'}},
                    {'rules': ['PROCESS-PATH,/usr/bin/curl,REJECT', 'MATCH,Switch']}):
                fixture(path, a, b)
                path.write_text(json.dumps(dict(json.loads(path.read_text()), **unsafe)))
                expected = '进程分流规则' if 'rules' in unsafe else '字段'
                result = client.call('refresh', subscription=active, error=expected)
                self.assertEqual(result['port'], port)
                self.assertTrue(result['connected'])
                self.assertTrue(client.call('probe', url=url, expected='B')['probe'])
            # This parses, but Mihomo has no cipher with this name. Keep the running snapshot.
            fixture(path, a, b)
            bad = json.loads(path.read_text())
            bad['proxies'][1].update(type='ss', cipher='test-invalid-cipher', password='dummy')
            path.write_text(json.dumps(bad))
            client.call('refresh', subscription=active, error='加载节点配置失败（HTTP 400）')
            self.assertTrue(client.call('probe', url=url, expected='B')['probe'])
            self.assertEqual(direct.hits, 0)

    def test_profile_choice_isolation_and_live_switch(self):
        with (test_node('A') as a, test_node('B') as b, test_node('DIRECT') as direct,
              Backend(self.base / 'state') as client):
            first_path, second_path = self.base / 'first.yaml', self.base / 'second.yaml'
            fixture(first_path, a, b)
            fixture(second_path, a, b)
            first = client.call('import', source=str(first_path), kind='local')['active']
            second = client.call('import', source=str(second_path), kind='local')['active']
            self.assertNotEqual(first, second)
            self.assertEqual(len(client.call('import', source=str(second_path), kind='local')['subscriptions']), 2)
            client.call('select', group='Switch', node='B')
            client.call('connect')
            url = f'http://127.0.0.1:{direct.server_port}/check'
            self.assertTrue(client.call('probe', url=url, expected='B')['probe'])
            client.call('activate', subscription=first)
            self.assertTrue(client.call('probe', url=url, expected='A')['probe'])
            fixture(second_path, a, b, first='B')
            client.call('refresh', subscription=second)
            self.assertTrue(client.call('probe', url=url, expected='A')['probe'])
            client.call('activate', subscription=second)
            self.assertTrue(client.call('probe', url=url, expected='B')['probe'])
            self.assertFalse(client.call('remove', subscription=second)['connected'])

    def test_wrong_digest_and_cancelled_start(self):
        with test_node('A') as a, test_node('B') as b:
            path = self.base / 'verify.yaml'
            fixture(path, a, b)
            with Backend(self.base / 'bad', digest='0' * 64) as broken:
                broken.call('import', source=str(path), kind='local')
                state = broken.call('connect', error='SHA-256 不匹配')
                self.assertFalse(state['connected'])
                self.assertFalse(list(broken.root.glob('core-*')))
            with Backend(self.base / 'cancel') as client:
                client.call('import', source=str(path), kind='local')
                request = client.send('connect')
                client.send('cancel')
                result = client.response()
                self.assertEqual(result['id'], request)
                self.assertFalse(result['state']['connected'])
                self.assertIsNotNone(result['error'])
                self.assertFalse(list(client.root.glob('core-*')))
                self.assertTrue(client.call('connect')['connected'])

    def test_residential_rule_and_global_chain(self):
        with (test_node('HOME') as home, front_node('FRONT-A', home) as a,
              front_node('FRONT-B', home) as b, test_node('DIRECT') as direct,
              test_node('REJECT-UPSTREAM') as rejected, Backend(self.base / 'state') as client):
            path = self.base / 'residential.yaml'
            fixture(path, a, b)
            document = json.loads(path.read_text())
            document['rules'][:0] = [
                f'DST-PORT,{direct.server_port},DIRECT',
                f'DST-PORT,{rejected.server_port},REJECT',
            ]
            path.write_text(json.dumps(document))
            client.call('import', source=str(path), kind='local')
            port = client.call('connect')['port']
            client.call('residential-profile', profile={
                'type': 'http', 'server': '127.0.0.1', 'port': home.server_port,
                'username': '', 'password': '',
            })
            client.call('front', residential=True, node='A')
            client.call('residential', enabled=True, mode='rule')
            normal_url = 'http://127.0.0.1:48522/test'
            self.assertTrue(client.call('probe', url=normal_url, expected='HOME')['probe'])
            self.assertEqual((a.tunnels, b.tunnels), (1, 0))
            direct_url = f'http://127.0.0.1:{direct.server_port}/test'
            self.assertTrue(client.call('probe', url=direct_url, expected='DIRECT')['probe'])
            client.call('probe', url=f'http://127.0.0.1:{rejected.server_port}/test',
                        expected='REJECT-UPSTREAM', error='回环请求失败')
            client.call('select', group='Switch', node='B')
            self.assertTrue(client.call('probe', url=normal_url, expected='HOME')['probe'])
            self.assertEqual((a.tunnels, b.tunnels), (1, 1))
            home.offline = True
            client.call('probe', url=normal_url, expected='HOME', error='回环请求失败')
            self.assertEqual((a.hits, b.hits, rejected.hits), (0, 0, 0))
            home.offline = False
            client.call('front', residential=True, node='A')
            client.call('residential', enabled=True, mode='global')
            self.assertTrue(client.call('probe', url=direct_url, expected='DIRECT')['probe'])
            self.assertEqual(proxy_body(port, 'http://192.0.2.77:48523/test'), (200, b'HOME'))
            self.assertGreater(a.tunnels, 1)
            client.call('residential', enabled=False, mode='rule')
            self.assertTrue(client.call('probe', url=normal_url, expected='FRONT-B')['probe'])
            client.call('front', node='A')
            client.call('normal', mode='global')
            self.assertEqual(proxy_body(port, 'http://192.0.2.77:48523/test'), (200, b'FRONT-A'))
            client.call('normal', mode='direct')
            self.assertTrue(client.call('probe', url=direct_url, expected='DIRECT')['probe'])
            self.assertEqual(rejected.hits, 0)

    def test_encrypted_reopen_and_temporary_latency(self):
        root = self.base / 'reopen'
        with test_node('sensitive-fake-marker') as a, test_node('B') as b:
            path = self.base / 'sensitive-fake-source.yaml'
            fixture(path, a, b)
            with Backend(root) as first:
                initial = first.call('import', source=str(path), kind='local')
                first.call('select', group='Switch', node='B')
            data = (root / 'catalog.sealed').read_bytes()
            self.assertNotIn(b'sensitive-fake-source', data)
            self.assertEqual((root / 'catalog.sealed').stat().st_mode & 0o777, 0o600)
            with Backend(root) as reopened:
                self.assertEqual(reopened.initial['state']['active'], initial['active'])
                self.assertEqual(reopened.initial['state']['groups'][0]['now'], 'B')
                result = reopened.speed('measure', group='Switch', node='B',
                                       url=f'http://127.0.0.1:{a.server_port}/latency')
                self.assertEqual(result['delay']['status'], 'success', result)
                self.assertGreaterEqual(result['delay']['milliseconds'], 0)
                self.assertFalse(result['connected'])
                self.assertFalse(list(root.glob('core-*')))
            (root / 'catalog.sealed').write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
            with Backend(root) as damaged:
                self.assertIn('无法访问加密订阅', damaged.initial['error'])

    def test_tls_refresh_rename_usage_and_group(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.Subscription, context) as remote,
              test_node('A') as a, test_node('B') as b):
            path = self.base / 'local.yaml'
            fixture(path, a, b)
            remote.body = path.read_bytes()
            remote.title = '本地订阅'
            url = f'https://127.0.0.1:{remote.server_port}/sub?token=private-test'
            root = self.base / 'tls'
            with Backend(root) as client:
                client.call('import', source=url, kind='https', error='证书')
            with Backend(root, trust=True) as client:
                state = client.call('import', source=url, kind='https')
                self.assertNotIn('private-test', json.dumps(state))
                sub = state['subscriptions'][0]
                self.assertEqual(sub['title'], remote.title)
                self.assertEqual(sub['usage']['remaining'], 900)
                self.assertEqual(sub['usage']['used'], 100)
                sid = sub['id']
                client.call('rename', subscription=sid, title='Work')
                client.call('rename', subscription=sid, title='x\ny', error='80')
                remote.title = 'private-test'
                self.assertEqual(client.call('refresh', subscription=sid)['subscriptions'][0]['title'], 'Work')
                latency = f'http://127.0.0.1:{a.server_port}/latency'
                for live in (False, True):
                    if live:
                        client.call('connect')
                    results = client.speed('measure-group', group='Switch', url=latency)
                    self.assertEqual(results['connected'], live)
                    self.assertEqual(sorted((r['node'], r['status']) for r in results['delays']),
                                     [('A', 'success'), ('B', 'success')])
                    if not live:
                        self.assertFalse(list(root.glob('core-*')))
                client.call('select', group='Switch', node='B')
                remote.body = b'script: {}'
                remote.title = 'Do not save'
                sealed = (root / 'catalog.sealed').read_bytes()
                client.call('refresh', subscription=sid, error='字段')
                self.assertEqual(sealed, (root / 'catalog.sealed').read_bytes())
                client.call('probe', url=latency, expected='B')
            with Backend(root) as client:
                self.assertEqual(client.initial['state']['subscriptions'][0]['title'], 'Work')
                state = client.call('rename', subscription=sid, title='')
                self.assertEqual(state['subscriptions'][0]['title'], 'Fallback')

    def browse(self, port):
        trust = ssl.create_default_context(cafile=str(self.base / 'ca.pem'))

        conn = http.client.HTTPSConnection('127.0.0.1', port, timeout=4, context=trust)
        conn.set_tunnel('page.test', 443)
        try:
            conn.request('GET', '/', headers={'Host': 'page.test', 'Connection': 'close'})
            with conn.getresponse() as response:
                self.assertEqual((response.status, response.read()), (200, b'PAGE'))
        finally:
            conn.close()

    def test_automatic_ip_through_residential(self):
        self.exercise_ip_path('mihomo')

    @unittest.skipUnless((RESOURCES / 'xray').is_file(), 'optional Xray missing')
    def test_automatic_ip_through_xray(self):
        self.exercise_ip_path('xray')

    def exercise_ip_path(self, engine):
        class IPPage(fixtures.WebPage):
            def do_GET(self):
                if self.path != '/json':
                    return super().do_GET()
                self.server.lookups += 1
                data = json.dumps(self.server.record).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.AuthHTTP) as home,
              fixtures.local_server(IPPage, context) as ordinary, fixtures.local_server(IPPage, context) as chained,
              front_node('A', home) as a, Backend(self.base / 'state', trust=True, ip_fixture=True) as client):
            a.page, home.page = ordinary, chained
            ordinary.record = dict(ip='1.1.1.1', loc='35.68,139.69')
            chained.record = dict(ip='8.8.8.8', loc='45.52,-122.68', city='Portland', region='Oregon', country='US')
            ordinary.lookups = chained.lookups = 0
            path = self.base / 'ip.yaml'
            fixture(path, a, a)
            client.call('import', source=str(path), kind='local')
            client.call('front', node='A')
            client.call('residential-profile', profile=dict(type='http', engine=engine, server='home.test', port=home.server_port,
                                                           username='fixture', password='dummy'))
            def observe(previous, residential):
                deadline = time.monotonic() + 8
                state = client.call('status')
                while state['ipPending'] and time.monotonic() < deadline:
                    time.sleep(0.05)
                    state = client.call('status')
                self.assertEqual(state['origin']['address'], 'origin')
                self.assertEqual(state['previous']['address'], previous)
                result = state['dashboard']['ip']
                self.assertEqual(result['status'], 'ok')
                self.assertEqual(result['address'], (chained if residential else ordinary).record['ip'])
                self.assertEqual(result['coords'], [45.5, -122.7] if residential else [35.7, 139.7])
                self.assertEqual(result['residential'], residential)
                self.assertEqual(result.get('viaNode'), 'A')
                if residential:
                    self.assertEqual(result['location'], 'US · Oregon · Portland')
            client.call('connect')
            observe('origin', False)
            client.call('check-residential', group='Switch')
            observe('1.1.1.1', True)
            client.call('residential', enabled=False, mode='rule')
            observe('8.8.8.8', False)
            self.assertEqual((ordinary.lookups, chained.lookups), (2, 1))
            client.call('residential', enabled=True, mode='rule')
            observe('1.1.1.1', True)
            self.assertFalse(client.call('disconnect')['dashboard'])
            client.call('connect')
            observe('origin', True)
            self.assertFalse(client.call('disconnect')['dashboard'])

    def test_residential_browser_https(self):
        context = fixtures.certificate(self.base)
        for kind, handler, tls in [('http', fixtures.AuthHTTP, None),
                                   ('https', fixtures.AuthHTTP, context),
                                   ('socks5', fixtures.AuthSOCKS, None)]:
            with (self.subTest(kind=kind), fixtures.local_server(handler, tls) as home,
                  fixtures.local_server(fixtures.WebPage, context) as page,
                  front_node('node', home) as front, Backend(self.base / kind, trust=True) as client):
                front.page = home.page = page
                path = self.base / 'web.yaml'
                fixture(path, front, front)
                client.call('import', source=str(path), kind='local')
                port = client.call('connect')['port']
                self.browse(port)
                self.assertEqual(page.accepted, 1)
                client.call('front', node='B', residential=True)
                for host in ('127.0.0.1', 'home.test'):
                    profile = dict(type=kind, server=host, port=home.server_port,
                                   username='fixture', password='dummy')
                    client.call('residential-profile', profile=profile)
                    for mode in ('rule', 'global'):
                        with self.subTest(host=host, mode=mode):
                            if mode == 'rule':
                                state = client.call('check-residential', group='Switch')
                                self.assertEqual(state['residentialCheck']['result'], 'passed')
                            else:
                                state = client.call('residential', enabled=True, mode=mode)
                            self.assertTrue(state['connected'] and state['residentialEnabled'])
                            before = (front.tunnels, home.accepted, page.accepted)
                            self.browse(port)
                            self.assertEqual((front.tunnels, home.accepted, page.accepted),
                                             tuple(n + 1 for n in before))
                    client.call('residential', enabled=False, mode='rule')
                # The controller can stay green even on an authentication error.
                client.call('residential-profile', profile=dict(profile, password='wrong'))
                client.call('residential', enabled=True, mode='rule')
                before = page.accepted
                with self.assertRaises((OSError, http.client.HTTPException)):
                    self.browse(port)
                self.assertTrue(client.call('status')['connected'])
                self.assertEqual(page.accepted, before)
                self.assertGreater(home.denied, 0)
                client.call('residential', enabled=False, mode='rule')
                self.browse(port)

    @unittest.skipUnless((RESOURCES / 'xray').is_file(), 'optional Xray missing')
    def test_xray_residential(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.AuthHTTP) as home,
              fixtures.local_server(fixtures.WebPage, context) as page,
              front_node('A', home) as a, front_node('B', home) as b,
              Backend(self.base / 'state', trust=True) as client):
            a.page = b.page = home.page = page
            path = self.base / 'xray.yaml'
            fixture(path, a, b)
            client.call('import', source=str(path), kind='local')
            client.call('select', group='Switch', node='A')
            port = client.call('connect')['port']
            profile = dict(type='http', engine='xray', server='home.test', port=home.server_port,
                           username='fixture', password='dummy')
            client.call('residential-profile', profile=dict(profile, password='wrong'))
            client.call('check-residential', error='407')
            self.assertGreater(home.denied, 0)
            client.call('residential-profile', profile=profile)
            state = client.call('check-residential')
            self.assertTrue(state['residentialEnabled'])
            self.browse(port)
            self.assertEqual(client.speed('measure-home')['homeDelay']['status'], 'success')
            self.assertEqual(b.tunnels, 0)
            client.call('select', group='Switch', node='B')
            self.browse(port)
            self.assertGreater(b.tunnels, 0)
            self.assertEqual(len(list(client.root.glob('bridge-*'))), 1)
            client.call('disconnect')
            self.assertFalse(list(client.root.glob('bridge-*')))

    def test_residential_check_preserves_connection(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.AuthHTTP, None) as home,
              fixtures.local_server(fixtures.WebPage, context) as page,
              front_node('A', home) as a, front_node('B', home) as b,
              Backend(self.base / 'state', trust=True) as client):
            a.page = b.page = home.page = page
            a.offline = True
            path = self.base / 'check.yaml'
            fixture(path, a, b)
            client.call('import', source=str(path), kind='local')
            client.call('select', group='Switch', node='B')
            port = client.call('connect')['port']
            profile = dict(type='http', server='home.test', port=home.server_port,
                           username='fixture', password='dummy')
            client.call('residential-profile', profile=dict(profile, password='wrong'))
            state = client.call('check-residential', group='Switch', error='407')
            self.assertFalse(state['residentialEnabled'])
            self.assertEqual(state['residentialCheck'], dict(result='residential', path='B'))
            self.assertGreater(home.denied, 0)
            self.browse(port)
            client.call('residential-profile', profile=profile)
            state = client.call('check-residential', group='Switch')
            self.assertTrue(state['residentialEnabled'])
            self.assertEqual(state['residentialCheck']['result'], 'passed')
            self.assertGreater(home.accepted, 0)
            self.assertEqual(a.tunnels, 0)
            b.offline = True
            state = client.call('check-residential', group='Switch', error='普通节点')
            self.assertTrue(state['residentialEnabled'] and state['connected'])
            self.assertEqual(state['residentialCheck']['result'], 'node')
            self.assertEqual(len(list(client.root.glob('core-*'))), 1)
            b.offline = False
            state = client.call('residential', enabled=False, mode='rule')
            self.assertFalse(state['residentialCheck'])
            self.browse(port)
            state = client.call('normal', mode='global', node='B')
            self.assertEqual(state['front'], 'B')
            state = client.call('check-residential', group='Switch')
            self.assertEqual(state['residentialCheck']['path'], 'B')
            self.assertEqual(state['residentialMode'], 'global')
            state = client.call('residential', enabled=True, mode='rule')
            self.assertFalse(state['residentialCheck'])
            self.assertEqual(state['normal'], 'rule')

    def test_residential_group_and_default(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.AuthHTTP, None) as home,
              fixtures.local_server(fixtures.WebPage, context) as page,
              front_node('A', home) as a, front_node('B', home) as b,
              Backend(self.base / 'state', trust=True) as client):
            a.page = b.page = home.page = page
            path = self.base / 'groups.yaml'
            fixture(path, a, b)
            data = json.loads(path.read_text())
            data['proxy-groups'].append(dict(name='Video', type='select', proxies=['B']))
            data['rules'].insert(0, 'DOMAIN-SUFFIX,video.test,Video')
            path.write_text(json.dumps(data))
            client.call('import', source=str(path), kind='local')
            client.call('residential-profile', profile=dict(type='http', server='home.test', port=home.server_port,
                                                             username='fixture', password='dummy'))
            a.offline = True
            state = client.call('check-residential', group='Video')
            self.assertTrue(state['autoFront'] and state['residentialEnabled'])
            self.assertEqual((state['front'], state['residentialCheck']['path']), ('B', 'B'))
            client.call('residential', enabled=False, mode='rule')
            client.call('select', group='Switch', node='A')
            a.offline = True
            state = client.call('check-residential', group='Video', error='普通节点')
            self.assertEqual(state['residentialCheck']['path'], 'A')
            self.assertFalse(state['residentialEnabled'] or state['connected'])
            a.offline = False
            state = client.call('check-residential', group='Video')
            self.assertEqual(state['residentialCheck']['path'], 'A')
            self.assertTrue(state['residentialEnabled'])
            self.assertFalse(list(client.root.glob('core-*')))
            state = client.call('connect')
            self.assertFalse(state['residentialCheck'])
            self.browse(state['port'])

    def test_residential_single_core_https(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.AuthSOCKS) as home,
              fixtures.local_server(fixtures.WebPage, context) as page,
              front_node('A', home) as a, Backend(self.base / 'state', trust=True) as client):
            home.page = a.page = page
            path = self.base / 'bridge.yaml'
            fixture(path, a, a)
            client.call('import', source=str(path), kind='local')
            port = client.call('connect')['port']
            client.call('residential-profile', profile=dict(type='socks5', server='home.test', port=home.server_port,
                                                             username='fixture', password='dummy'))
            client.call('front', node='A')
            client.call('check-residential', group='Switch')
            for mode in ('rule', 'global'):
                if mode == 'global':
                    client.call('residential', enabled=True, mode='global', node='A')
                before = home.accepted
                self.browse(port)
                self.assertEqual(home.accepted, before + 1)

    def test_old_fixed_node_choices(self):
        sys.path[:0] = [str(RESOURCES), str(RESOURCES / 'engine')]
        from backend import Catalog, normalize_model
        root = self.base / 'old'
        with test_node('A') as a, test_node('B') as b:
            path = self.base / 'legacy.yaml'
            fixture(path, a, b)
            with Backend(root) as client:
                client.call('import', source=str(path), kind='local')
                client.call('residential-profile', profile=dict(type='http', server='127.0.0.1', port=3128))
            store = Catalog(root, RESOURCES / 'catalog-vault', (self.base / '.fixture-key').read_bytes())
            records, active, settings = store.load(normalize_model)
            settings.update(enabled=True, normal='rule', mode='global')
            records[active].update(residentialFront='B')
            store.save(records, active, settings)
            with Backend(root) as client:
                self.assertEqual(client.initial['state']['front'], 'B')
                self.assertIsNone(client.initial['state']['legacyFront'])
            records[active].update(front='A')
            store.save(records, active, settings)
            with Backend(root) as client:
                state = client.call('connect')
                self.assertEqual((state['front'], state['legacyFront']), ('A', 'B'))
                client.call('residential', enabled=False, mode='global')
                client.call('check-residential', error='共用')
                state = client.call('front', node='B')
                self.assertIsNone(state['legacyFront'])
            with Backend(root) as client:
                state = client.initial['state']
                self.assertEqual((state['front'], state['legacyFront'], state['normal']), ('B', None, 'global'))

    def test_authenticated_residential(self):
        context = fixtures.certificate(self.base)
        for kind, handler, tls in [('socks5', fixtures.AuthSOCKS, None),
                                   ('http', fixtures.AuthHTTP, None),
                                   ('https', fixtures.AuthHTTP, context)]:
            with (self.subTest(kind=kind), fixtures.local_server(handler, tls) as home,
                  front_node('FRONT', home) as front, Backend(self.base / kind, trust=True) as client):
                path = self.base / 'auth.yaml'
                fixture(path, front, front)
                client.call('import', source=str(path), kind='local')
                client.call('connect')
                client.call('front', node='A')
                for password in ('wrong', 'dummy'):
                    profile = dict(type=kind, server='127.0.0.1', port=home.server_port,
                                   username='fixture', password=password)
                    state = client.call('residential-profile', profile=profile)
                    self.assertNotIn(password, json.dumps(state))
                    client.call('residential', enabled=True, mode='rule')
                    client.call('probe', url='http://127.0.0.1:48321/test', expected='HOME',
                                error='回环请求失败' if password == 'wrong' else None)
                    client.call('residential', enabled=False, mode='rule')
                self.assertGreaterEqual(home.denied, 1)
                self.assertEqual(home.accepted, 1)
                self.assertEqual(front.hits, 0)

    def test_group_cancel_releases_temporary_core(self):
        with test_node('HELD') as node, Backend(self.base / 'state') as client:
            source = self.base / 'held.yaml'
            fixture(source, node, node)
            client.call('import', source=str(source), kind='local')
            node.hold = True
            node.ready, node.ended = threading.Event(), threading.Event()
            state = client.call('measure-group', group='Switch',
                                url=f'http://127.0.0.1:{node.server_port}/delay')
            self.assertEqual(state['speedTotal'], 2)
            self.assertTrue(node.ready.wait(4))
            state = client.call('cancel-speed')
            self.assertEqual(state['speedTotal'], 0)
            self.assertEqual(state['delays'], [])
            await_condition(lambda: not list(client.root.glob('core-*')))
            self.assertTrue(client.call('connect')['connected'])

    def test_speed_progress_and_interruption(self):
        with test_node('HELD') as slow, test_node('FAST') as fast, Backend(self.base / 'state') as client:
            path = self.base / 'speed.yaml'
            fixture(path, slow, fast)
            client.call('import', source=str(path), kind='local')
            client.call('connect')
            slow.hold = True
            slow.ready, slow.ended = threading.Event(), threading.Event()
            url = f'http://127.0.0.1:{fast.server_port}/delay'
            self.assertEqual(client.call('measure-all', url=url)['speedTotal'], 2)
            self.assertTrue(slow.ready.wait(2))
            await_condition(lambda: client.call('status')['speedDone'] == 1)
            state = client.call('favorite', node='B')
            self.assertIn('B', state['favorites'])
            self.assertEqual(state['delay']['node'], 'B')
            self.assertEqual(state['speedTotal'], 2)
            state = client.call('select', group='Switch', node='B')
            self.assertEqual(state['speedTotal'], 0)
            self.assertEqual(state['groups'][0]['now'], 'B')
            self.assertTrue(state['connected'])
            slow.ready.clear()
            client.call('measure', group='Switch', node='A', url=url)
            self.assertTrue(slow.ready.wait(2))
            start = time.monotonic()
            state = client.call('disconnect')
            self.assertFalse(state['connected'] or state['speedTotal'])
            self.assertLess(time.monotonic() - start, 3)
            # The cancelled A result cannot overwrite the completed B sample.
            self.assertEqual([r['node'] for r in client.call('status')['delays']], ['B'])

    def test_process_matrix(self):
        import shutil
        binary = self.base / 'fixture-client'
        subprocess.run(['xcrun', 'clang', Path(__file__).with_name('fixture-client.c'),
                        '-lcurl', '-o', binary], check=True)
        clients = []
        for name in ('Default', 'Original', 'Strict.app'):
            path = self.base.resolve() / name / 'Contents/MacOS/Client'
            path.parent.mkdir(parents=True)
            shutil.copy(binary, path)
            clients.append(path)
        ordinary, original, strict = clients
        helper = strict.parent / 'Helper'
        shutil.copy(strict, helper)
        with (test_node('HOME') as home, front_node('A', home) as a,
              front_node('B', home) as b, Backend(self.base / 'state') as client):
            source = self.base / 'routes.yaml'
            fixture(source, a, b)
            sid = client.call('import', source=str(source), kind='local')['active']
            client.call('app', path=str(original), policy='original')
            client.call('app', path=str(strict), policy='residential')
            client.call('app', path=str(helper), policy='original', error='应用包')
            client.call('app', path='/bin/sh', policy='original', error='共享宿主')
            client.call('residential-profile', profile=dict(type='http', server='127.0.0.1',
                                                           port=home.server_port))
            client.call('front', node='B', residential=True)
            port = client.call('connect')['port']

            def request(executable, expected, scheme='http'):
                result = subprocess.run([executable, f'{scheme}://127.0.0.1:{port}', 'get'],
                                        env={'HOME': str(self.base)},
                                        capture_output=True, timeout=8)
                self.assertEqual(result.stdout, expected, (result.returncode, result.stderr, client.call('status')['gateReason']))
                self.assertEqual(result.returncode == 0, bool(expected))

            for enabled, mode, expected in ((False, 'rule', b'A'), (True, 'rule', b'HOME'),
                                             (True, 'global', b'HOME')):
                client.call('residential', enabled=enabled, mode=mode)
                request(ordinary, expected)
                request(original, b'A')
                before = b.tunnels
                request(strict, b'HOME' if enabled else b'')
                self.assertEqual(b.tunnels - before, int(enabled))
                request(helper, b'HOME' if enabled else b'', 'socks5h')

            def revoke(action, **fields):
                home.hold = True
                home.ready, home.ended = threading.Event(), threading.Event()
                with subprocess.Popen([strict, f'http://127.0.0.1:{port}', 'tunnel'],
                                      stdout=subprocess.PIPE) as held:
                    self.assertTrue(home.ready.wait(3))
                    client.call(action, **fields)
                    self.assertTrue(home.ended.wait(1))
                    self.assertNotEqual(held.wait(timeout=1), 0)
                home.hold = False

            revoke('refresh', subscription=sid)
            request(strict, b'HOME')
            revoke('front', node='A', residential=True)
            request(strict, b'HOME')
            with socket.create_connection(('127.0.0.1', port), timeout=3) as sock:
                sock.sendall(b'\x05\x01\x00')
                self.assertEqual(sock.recv(2), b'\x05\x00')
                sock.sendall(b'\x05\x03\x00')
                self.assertEqual(sock.recv(1), b'')
            self.assertIn('CONNECT', client.call('status')['gateReason'])
            home.offline = True
            hits = (a.hits, b.hits)
            request(strict, b'')
            self.assertEqual((a.hits, b.hits), hits)
            home.offline = False
            a.offline = True
            request(strict, b'')
            self.assertEqual((a.hits, b.hits), hits)
            a.offline = False
            revoke('residential', enabled=False, mode='rule')
            request(strict, b'')
            strict.rename(strict.with_name('Renamed'))
            request(helper, b'')
            self.assertIn('已移动', client.call('status')['gateReason'])
            client.call('disconnect')
            self.check_released(client, port)
            client.call('app', path=str(strict), policy='default')

    def test_isolated_keychain_rebuild(self):
        helper = self.base / 'vault'
        env = dict(os.environ, HOME=str(self.base), CFFIXED_USER_HOME=str(self.base))

        def build():
            subprocess.run(['xcrun', 'swiftc', '-suppress-warnings', '-D', 'ISOLATED_KEYCHAIN',
                            '-O', Path(__file__).with_name('vault.swift'), '-o', helper], check=True)

        def run(action, data):
            return subprocess.run([helper, action], input=data, capture_output=True, timeout=8,
                                  check=True, cwd=self.base, env=env).stdout

        build()
        try:
            encrypted = run('seal', b'fixture')
            self.assertNotIn(b'fixture', encrypted)
            build()
            self.assertEqual(run('open', encrypted), b'fixture')
        finally:
            if (self.base / 'fixture.keychain-db').exists():
                run('--cleanup', b'')

    def test_firefox_profiles_and_revocation(self):
        import fcntl
        one, two = (self.base / name for name in ('First', 'Second'))
        old = b'user_pref("network.proxy.type", 4);\n'
        for folder in (one, two):
            folder.mkdir()
            (folder / 'prefs.js').write_bytes(old)
        user = one / 'user.js'
        user.write_bytes(b'// personal')
        root = self.base / 'browser'
        url = 'http://fixture.invalid:48901/proof'
        with (test_node('HOME') as home, front_node('A', home) as a, front_node('B', home) as b):
            source = self.base / 'profiles.yaml'
            fixture(source, a, b)
            with Backend(root) as client:
                with (one / '.parentlock').open('w') as lock:
                    fcntl.lockf(lock, fcntl.LOCK_EX)
                    client.call('bind-firefox', directory=str(one), error='完全退出')
                client.call('import', source=str(source), kind='local')
                state = client.call('bind-firefox', directory=str(one))
                port = state['firefox']['port']
                self.assertIn(str(port).encode(), user.read_bytes())
                client.call('bind-firefox', directory=str(two), error='解除已有')
                self.assertFalse((two / 'user.js').exists())
                self.assertEqual(proxy_body(port, url)[0], 502)
            await_condition(lambda: not open_port(port))
            with Backend(root) as client:
                self.assertEqual(client.initial['state']['firefox']['port'], port)
                client.call('residential-profile', profile=dict(type='http', server='127.0.0.1',
                                                               port=home.server_port))
                client.call('front', node='B', residential=True)
                client.call('connect')
                state = client.call('residential', enabled=True, mode='rule')
                self.assertTrue(state['firefox']['armed'])
                self.assertEqual(proxy_body(port, url), (200, b'HOME'))
                self.assertEqual((a.tunnels, b.tunnels), (0, 1))
                with socket.create_connection(('127.0.0.1', port), timeout=5) as conn:
                    conn.sendall(b'CONNECT fixture.invalid:443 HTTP/1.1\r\nHost: fixture.invalid:443\r\n\r\n')
                    self.assertIn(b'200', conn.recv(4096))
                    client.call('front', node='A', residential=True)
                    self.assertEqual(conn.recv(1), b'')
                self.assertEqual(proxy_body(port, url), (200, b'HOME'))
                self.assertEqual(a.tunnels, 1)
                client.call('residential', enabled=False, mode='rule')
                self.assertEqual(proxy_body(port, url)[0], 502)
                client.call('disconnect')
                (one / 'prefs.js').write_bytes(b'user_pref("network.proxy.type", 1);\n'
                                              b'user_pref("unrelated", 8);\n')
                client.call('unbind-firefox')
                self.assertEqual(user.read_bytes(), b'// personal')
                self.assertEqual((one / 'prefs.js').read_bytes(), old + b'user_pref("unrelated", 8);\n')
                client.call('bind-firefox', directory=str(two))
                client.call('unbind-firefox')
                self.assertFalse((two / 'user.js').exists())
                self.assertEqual((two / 'prefs.js').read_bytes(), old)

    def test_migration_preview_encrypted_undo(self):
        sys.path[:0] = [str(RESOURCES), str(RESOURCES / 'engine')]
        from backend import Catalog, CoreError, normalize_model, recovery
        legacy = self.base / 'browser-switch'
        legacy.mkdir()
        source = legacy / 'residential.json'
        source.write_text(json.dumps(dict(type='http', server='127.0.0.1', port=23456,
                                          username='example', password='fake-private')))
        (legacy / 'browser-mode').write_text('strict-clash')
        old = source.read_bytes()
        root = self.base / 'state'
        with Backend(root) as client:
            preview = client.call('legacy-preview', directory=str(legacy))['preview']
            self.assertEqual(preview, dict(protocol='http', credentials=True, markers=['browser-mode']))
            self.assertFalse((root / 'catalog.sealed').exists())
        store = Catalog(root, RESOURCES / 'catalog-vault', (self.base / '.fixture-key').read_bytes())
        store.save({}, None, dict(normal='direct'))
        before = store.path.read_bytes()
        migration = recovery.LegacyMigration(legacy)
        digest = migration.preview()['digest']
        with self.assertRaises(CoreError):
            migration.apply(store, normalize_model, digest, confirmed=True, old_stopped=lambda: False)
        self.assertEqual(before, store.path.read_bytes())
        migration.apply(store, normalize_model, digest, confirmed=True, old_stopped=lambda: True)
        updated = store.path.read_bytes()
        self.assertNotIn(b'fake-private', updated)
        self.assertFalse(store.load(normalize_model)[2]['enabled'])
        self.assertEqual(source.read_bytes(), old)
        store.save({}, None, dict(normal='rule'))
        with self.assertRaises(CoreError):
            migration.undo(store)
        self.assertEqual(store.load(normalize_model)[2]['normal'], 'rule')
        store.path.write_bytes(updated)
        migration.undo(store)
        self.assertEqual(before, store.path.read_bytes())
        self.assertFalse((root / 'migration.sealed').exists())

    def test_network_recovery_and_tun_syntax(self):
        sys.path[:0] = [str(RESOURCES), str(RESOURCES / 'engine')]
        from backend import CoreError, recovery
        services = {'wifi': {'HTTPEnable': 0, 'HTTPProxy': 'before', 'HTTPPort': 9000},
                    'wired': {'ExceptionsList': ['*.test']}}
        with self.assertRaises(CoreError):
            recovery.proxy_plan(services, 34567, confirmed=False)
        plan = recovery.proxy_plan(services, 34567, confirmed=True)
        applied = {name: dict(row['after']) for name, row in plan.items()}
        self.assertEqual(recovery.restore_plan(plan, applied), services)
        applied['wifi']['HTTPProxy'] = 'other'
        applied['wifi']['HTTPPort'] = 9010
        applied['new'] = {'HTTPEnable': 0}
        restored = recovery.restore_plan(plan, applied)
        self.assertEqual(restored['wifi'], dict(HTTPProxy='other', HTTPPort=9010, HTTPEnable=1))
        self.assertEqual(restored['new'], applied['new'])
        self.assertEqual(restored['wired'], services['wired'])
        for vpn, protected in ((True, False), (False, True)):
            with self.assertRaises(CoreError):
                recovery.tun_candidate(34567, vpn_active=vpn, protected_apps=protected)
        doc = recovery.tun_candidate(34567, vpn_active=False, protected_apps=False)
        path = self.base / 'tun.yaml'
        path.write_text(json.dumps(doc))
        before = subprocess.check_output(['/usr/sbin/scutil', '--proxy'])
        result = subprocess.run([RESOURCES / 'mihomo', '-t', '-d', self.base, '-f', path],
                                cwd=self.base, env={'HOME': str(self.base)}, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(before, subprocess.check_output(['/usr/sbin/scutil', '--proxy']))

    def test_link_without_query(self):
        import base64
        token = base64.urlsafe_b64encode(b'aes-128-gcm:fixture-secret').decode().rstrip('=')
        path = self.base / 'link.txt'
        path.write_text('ss://' + token + '@127.0.0.1:39101#Local')
        with Backend(self.base / 'state') as client:
            state = client.call('import', source=str(path), kind='local')
            self.assertEqual(state['proxies'], ['Local'])
            self.assertNotIn('fixture-secret', json.dumps(state))
            self.assertTrue(client.call('connect')['connected'])

    def test_launch_services_and_external_link(self):
        import plistlib
        bundle = self.base / 'LaunchFixture.app'
        executable = bundle / 'Contents/MacOS/LaunchFixture'
        executable.parent.mkdir(parents=True)
        (bundle / 'Contents/Info.plist').write_bytes(plistlib.dumps({
            'CFBundleIdentifier': 'io.relayharbor.fixture.' + os.urandom(6).hex(),
            'CFBundleName': 'LaunchFixture', 'CFBundleExecutable': executable.name,
            'CFBundlePackageType': 'APPL', 'LSUIElement': True,
        }))
        subprocess.run(['xcrun', 'clang', '-fobjc-arc', Path(__file__).with_name('fixture-launch.m'),
                        '-framework', 'AppKit', '-lcurl', '-o', executable], check=True)
        with (test_node('HOME') as home, front_node('A', home) as front, Backend(self.base / 'state') as client):
            source = self.base / 'launch.yaml'
            fixture(source, front, front)
            client.call('import', source=str(source), kind='local')
            client.call('app', path=str(executable), policy='residential')
            client.call('residential-profile', profile=dict(type='http', server='127.0.0.1',
                                                           port=home.server_port))
            client.call('front', node='A', residential=True)
            client.call('residential', enabled=True, mode='rule')
            port = client.call('connect')['port']
            (self.base / 'port').write_text(str(port))
            result = self.base / 'result'
            for args, label in [([bundle], 'launch'), (['-a', bundle, 'relayharbor-test://local/proof'], 'URL')]:
                subprocess.run(['/usr/bin/open', '-g', '-n', '-W', *args], check=True, timeout=10)
                self.assertEqual(result.read_text(), label + ' HOME')
                result.unlink()
            self.assertEqual((front.tunnels, front.hits), (2, 0))

    def test_geo_import_refresh_reopen_and_route(self):
        root = self.base / 'geo'
        path = self.base / 'geo.yaml'
        with test_node('country') as a, test_node('other') as b:
            fixture(path, a, b)
            doc = json.loads(path.read_text())
            doc['rules'] = ['GEOIP,CN,A,no-resolve', 'MATCH,B']
            path.write_text(json.dumps(doc))
            with Backend(root) as client:
                sid = client.call('import', source=str(path), kind='local')['active']
                port = client.call('connect')['port']
                (work,) = root.glob('core-*')
                self.assertEqual((work / 'Country.mmdb').read_bytes(), (RESOURCES / 'geo/Country.mmdb').read_bytes())
                self.assertFalse((work / 'geosite.dat').exists())
                # Numeric destinations are request metadata only. Both rules point
                # to loopback HTTP servers that answer without forwarding.
                self.assertEqual(proxy_body(port, 'http://223.5.5.5/check'), (200, b'country'))
                self.assertEqual(proxy_body(port, 'http://192.0.2.1/check'), (200, b'other'))
                doc['dns'] = {'enable': True, 'nameserver': ['127.0.0.1:9'], 'fallback': ['127.0.0.1:9'],
                              'fallback-filter': {'geoip': True, 'geoip-code': 'CN', 'geosite': ['gfw']}}
                path.write_text(json.dumps(doc))
                self.assertTrue(client.call('refresh', subscription=sid)['connected'])
                self.assertEqual((work / 'geosite.dat').read_bytes(), (RESOURCES / 'geo/geosite.dat').read_bytes())
                self.assertEqual(proxy_body(port, 'http://223.5.5.5/check'), (200, b'country'))
                client.call('disconnect')
                self.check_released(client, port)
            with Backend(root) as fresh:
                self.assertEqual(fresh.initial['state']['active'], sid)
                result = fresh.speed('measure', group='Switch', node='B',
                                    url=f'http://127.0.0.1:{a.server_port}/latency')
                self.assertEqual(result['delay']['status'], 'success')
                self.assertFalse(list(root.glob('core-*')))
                port = fresh.call('connect')['port']
                self.assertEqual(proxy_body(port, 'http://223.5.5.5/check'), (200, b'country'))

    def test_geosite_over_https(self):
        context = fixtures.certificate(self.base)
        with (fixtures.local_server(fixtures.Subscription, context) as remote,
              test_node('site') as a, test_node('other') as b,
              Backend(self.base / 'state', trust=True) as client):
            path = self.base / 'offline.yaml'
            fixture(path, a, b)
            doc = json.loads(path.read_text())
            doc['rules'] = ['GEOSITE,google,A', 'GEOIP,CN,A,no-resolve', 'MATCH,B']
            remote.body = json.dumps(doc).encode()
            remote.title = 'Geo test'
            url = f'https://127.0.0.1:{remote.server_port}/sub'
            active = client.call('import', source=url, kind='https')['active']
            port = client.call('connect')['port']
            self.assertEqual(proxy_body(port, 'http://www.google.com/check'), (200, b'site'))
            self.assertEqual(proxy_body(port, 'http://not-a-site.invalid/check'), (200, b'other'))
            doc['rules'][0] = 'GEOSITE,../unsafe,A'
            remote.body = json.dumps(doc).encode()
            self.assertTrue(client.call('refresh', subscription=active, error='域名分类')['connected'])
            self.assertEqual(proxy_body(port, 'http://www.google.com/check'), (200, b'site'))

    def test_geo_invalid_database_prevents_load(self):
        sys.path[:0] = [str(RESOURCES), str(RESOURCES / 'engine')]
        from backend import config_model, subscriptions
        from unittest.mock import Mock
        source = self.base / 'geo'
        source.mkdir()
        work = self.base / 'work'
        work.mkdir()
        host = SimpleNamespace(port=17890, directory=work, geo_directory=source)
        model = config_model.normalize_subscription({
            'proxies': [dict(name='A', type='http', server='127.0.0.1', port=62101)],
            'rules': ['GEOIP,CN,DIRECT', 'MATCH,A']})
        api = Mock()
        session = subscriptions.ConfigSession(host, api)
        for mode in ('missing', 'corrupt', 'link'):
            db = source / 'Country.mmdb'
            if mode == 'corrupt':
                db.write_bytes(b'not a database')
            if mode == 'link':
                db.unlink()
                db.symlink_to(RESOURCES / 'geo/Country.mmdb')
            with self.assertRaisesRegex(config_model.ConfigError, 'Country.mmdb') as error:
                session.preflight(model)
            self.assertNotIn('LOCALAPPDATA', str(error.exception))
            api.load_config.assert_not_called()

    def test_full_client_starts_disconnected(self):
        # Read initial status in a fresh, empty directory. No vault operation,
        # network request, permission dialog or system write is involved.
        result = subprocess.run([PYTHON, '-I', '-B', '-S', RESOURCES / 'backend.py',
                                 self.base / 'empty', RESOURCES / 'mihomo',
                                 (RESOURCES / 'mihomo.sha256').read_text().strip(),
                                 RESOURCES / 'check-socket', RESOURCES / 'catalog-vault'],
                                input=b'', capture_output=True, timeout=5, check=True)
        state = json.loads(result.stdout)['state']
        self.assertCountEqual(state['geoFiles'], ['Country.mmdb', 'geosite.dat'])
        self.assertTrue(state['networkAvailable'])
        import plistlib
        info = plistlib.loads((APP / 'Contents/Info.plist').read_bytes())
        self.assertEqual(state['tunLab'], info.get('RelayHarborTUNLab', False))
        self.assertIsNone(state['tunDevice'])
        self.assertEqual((state['connected'], state['takeover'], state['pending']), (False, 'local', 'local'))

    def test_icon_and_isolated_network_writes(self):
        import plistlib
        info = plistlib.loads((APP / 'Contents/Info.plist').read_bytes())
        iconset = self.base / 'Beacon.iconset'
        subprocess.run(['/usr/bin/iconutil', '-c', 'iconset', '-o', iconset,
                        RESOURCES / info['CFBundleIconFile']], check=True, timeout=5)
        for size, scale in ((16, ''), (16, '@2x'), (32, ''), (32, '@2x'),
                            (128, ''), (128, '@2x'), (256, '')):
            self.assertTrue((iconset / f'icon_{size}x{size}{scale}.png').is_file())
        for helper in (('system-proxy', 'tun-lease') if info.get('RelayHarborTUNLab') else ('system-proxy',)):
            self.assertTrue(os.access(RESOURCES / helper, os.X_OK))
        with Backend(self.base / 'state') as client:
            self.assertFalse(client.initial['state']['networkAvailable'])
            fixture(self.base / 'demo.yaml', SimpleNamespace(server_port=61000),
                    SimpleNamespace(server_port=61001))
            client.call('import', source=str(self.base / 'demo.yaml'), kind='local')
            for mode in ('system', 'tun'):
                self.assertFalse(client.call('connect', takeover=mode, error='未开放')['connected'])

    def test_atlas_route_and_status(self):
        src = Path(__file__).resolve().parent
        (self.base / 'atlas-geography.json').write_bytes((RESOURCES / 'atlas-geography.json').read_bytes())
        binary = self.base / 'test-atlas'
        sources = [src / (name + '.swift') for name in ('Theme', 'HelperChannel', 'ClientModel', 'AtlasMap', 'test_atlas')]
        subprocess.run(['xcrun', 'swiftc', *sources, '-o', binary], check=True)
        subprocess.run([binary], check=True, timeout=15)

    def test_window_menu_and_graceful_exit(self):
        with test_node('A') as a, test_node('B') as b:
            fixture(self.base / 'fixture.yaml', a, b)
            completed = subprocess.run([str(EXECUTABLE), '--ui-smoke', str(self.base)],
                                       capture_output=True, text=True, timeout=35)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertIn('menu reopen verified', completed.stdout)
            for stage in (0, 2, 3, 4, 5, 6, 9, 11, 13, 16, 17):
                self.assertGreater((self.base / f'home-{stage}.png').stat().st_size, 10000)
            self.assertFalse(list(self.base.glob('core-*')))


if __name__ == '__main__':
    checksum = hashlib.sha256((RESOURCES / 'mihomo').read_bytes()).hexdigest()
    assert checksum == (RESOURCES / 'mihomo.sha256').read_text().strip()
    unittest.main()
