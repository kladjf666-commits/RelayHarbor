"""T03 authenticated controller tests: real candidate, loopback fixtures only."""
import asyncio
import http.client
import json
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared')]
import control
import core_api
import core_host
import engine
import guard
import relay
import test_core_host as t02

CANDIDATE = t02.CANDIDATE
CANDIDATE_SHA256 = t02.CANDIDATE_SHA256
CANDIDATE_VERSION = t02.CANDIDATE_VERSION
record = t02.record
skip_without_candidate = t02.skip_without_candidate
CREATE_NO_WINDOW = 0x08000000


class LoopbackServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(10)
        try:
            while True:
                data = self.request.recv(4096)
                if not data:
                    return
                self.request.sendall(data)
        except OSError:
            return


class Proxy204Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
            self.server.requests.append(data)
            if data.startswith(b'CONNECT '):
                self.request.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                inner = b''
                while b'\r\n\r\n' not in inner:
                    chunk = self.request.recv(4096)
                    if not chunk:
                        return
                    inner += chunk
                self.server.requests.append(inner)
            self.request.sendall(
                b'HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
        except OSError:
            return


class CounterHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.hits.append(True)
        try:
            self.request.settimeout(1)
            self.request.recv(4096)
        except OSError:
            pass


class FixtureHandler(socketserver.BaseRequestHandler):
    def reply(self, status, body, extra=None):
        headers = ['HTTP/1.1 {} {}'.format(status, 'OK' if status == 200 else 'Other'),
                   'Content-Length: {}'.format(len(body)),
                   'Content-Type: application/json', 'Connection: close']
        for key, value in (extra or []):
            headers.append('{}: {}'.format(key, value))
        try:
            self.request.sendall(('\r\n'.join(headers) + '\r\n\r\n').encode('ascii') + body)
        except OSError:
            pass

    def handle(self):
        server = self.server
        self.request.settimeout(3)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    break
                data += chunk
        except OSError:
            return
        server.requests.append(data)
        server.started.set()
        if server.mode == 'normal':
            self.reply(200, b'{"meta":true,"version":"v1.19.35"}')
        elif server.mode == 'wrongversion':
            self.reply(200, b'{"meta":true,"version":"v0.0.0"}')
        elif server.mode == 'malformed':
            self.reply(200, b'not valid json')
        elif server.mode == 'redirect':
            self.reply(302, b'', [('Location', 'http://127.0.0.1:{}/'.format(server.target_port))])
        elif server.mode == 'slow':
            try:
                time.sleep(server.delay)
                self.reply(200, b'{"meta":true,"version":"v1.19.35"}')
            except OSError:
                pass
        elif server.mode == 'pending_body':
            self.request.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 40\r\n'
                                 b'Connection: close\r\n\r\n')
            server.release.wait(4)


class FixtureServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, mode='malformed', delay=1.0, target_port=0):
        self.mode = mode
        self.delay = delay
        self.target_port = target_port
        self.requests = []
        self.started = threading.Event()
        super().__init__(('127.0.0.1', 0), FixtureHandler)


class WriteHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
            line = data.split(b'\r\n', 1)[0].decode('ascii', 'replace')
            parts = line.split()
            method = parts[0] if parts else ''
            path = parts[1] if len(parts) > 1 else ''
            self.server.requests.append((method, path))
            if method in ('PUT', 'DELETE'):
                self.server.puts += 1
                time.sleep(self.server.delay)
                return
            if method == 'GET' and path == '/version':
                body = b'{"meta":true,"version":"v1.19.35"}'
            elif method == 'GET' and path == '/proxies':
                body = json.dumps({'proxies': {
                    'Select': {'name': 'Select', 'now': self.server.now,
                               'all': ['A', 'B']}}}).encode('utf-8')
            elif path == '/rules':
                body = b'{"rules":[]}'
            elif path == '/connections':
                body = b'{"connections":[{"id":"keep"}]}'
            else:
                body = b'{}'
            headers = ('HTTP/1.1 200 OK\r\nContent-Length: {}\r\n'
                       'Content-Type: application/json\r\nConnection: close\r\n\r\n'
                       .format(len(body))).encode('ascii')
            self.request.sendall(headers + body)
        except OSError:
            return


class WriteServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, now='B', delay=1.0):
        self.now = now
        self.delay = delay
        self.requests = []
        self.puts = 0
        super().__init__(('127.0.0.1', 0), WriteHandler)


class FakeHost:
    def __init__(self, port, secret='fixture-secret'):
        self.control_port = port
        self.control_secret = secret
        self.instance_id = 'fixture-instance'
        self.pid = os.getpid()
        self.running = True
        self.expected_version = 'v1.19.35'


class _Workspace:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        return self.name

    def __exit__(self, exc_type, exc, tb):
        return False


def workspace(case):
    """Clean the temp root after every host/server cleanup registered later."""
    temp = tempfile.TemporaryDirectory()
    case.addCleanup(temp.cleanup)
    return _Workspace(temp.name)


def serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def counter(address=('127.0.0.1', 0)):
    server = LoopbackServer(address, CounterHandler)
    server.hits = []
    return serve(server)


def close_server(server):
    if server is None:
        return
    try:
        server.shutdown()
    except Exception:
        pass
    try:
        server.server_close()
    except Exception:
        pass


def wait_connection(api, source_port, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        items = api.connections().get('connections') or []
        for item in items:
            metadata = item.get('metadata') or {}
            if str(metadata.get('sourcePort')) == str(source_port):
                return item
        time.sleep(0.05)
    return None


def connection_gone(api, ident, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        items = api.connections().get('connections') or []
        if all(item.get('id') != ident for item in items):
            return True
        time.sleep(0.05)
    return False


def process_command_line(pid):
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    command = '(Get-CimInstance Win32_Process -Filter "ProcessId={}").CommandLine'.format(pid)
    return subprocess.check_output(
        [str(powershell), '-NoProfile', '-NonInteractive', '-Command', command],
        timeout=10, creationflags=CREATE_NO_WINDOW).decode('utf-8', 'replace')


def service_config(port, rules='MATCH,DIRECT'):
    return '''mode: rule
mixed-port: {}
bind-address: 127.0.0.1
allow-lan: false
geo-auto-update: false
log-level: warning
dns:
  enable: false
tun:
  enable: false
profile:
  store-selected: false
proxies:
- name: A
  type: http
  server: 127.0.0.1
  port: 39002
- name: B
  type: http
  server: 127.0.0.1
  port: 39003
proxy-groups:
- name: Select
  type: select
  proxies:
  - A
  - B
  - DIRECT
rules:
- {}
'''.format(port, rules)


@skip_without_candidate
class Control(unittest.TestCase):
    def test_load_dict_as_mihomo_payload(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host)
            api.load_config({'mode': 'rule', 'mixed-port': host.port, 'allow-lan': False,
                             'geo-auto-update': False, 'rules': ['MATCH,REJECT']})
            self.assertEqual(api.rules()[-1]['proxy'], 'REJECT')

    def start(self, tmp):
        host = core_host.CoreHost(
            str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
            work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
        host.start()
        self.addCleanup(host.stop)
        return host

    def test_version_load_readback_and_selection(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            self.assertEqual(core_host._loopback_listener_pid(host.control_port), host.pid)
            config_text = Path(host.config_path).read_text(encoding='utf-8')
            self.assertIn('external-controller: 127.0.0.1:{}'.format(host.control_port),
                          config_text)
            self.assertIn(json.dumps(host.control_secret), config_text)
            version = api.version()
            self.assertEqual(version['version'], 'v1.19.35')
            self.assertTrue(version.get('meta'))
            self.assertEqual(api.configs()['mode'], 'rule')
            payload = service_config(host.port)
            api.load_config(payload)
            rules = api.rules()
            self.assertEqual(rules[-1]['type'].lower(), 'match')
            self.assertEqual(rules[-1]['proxy'], 'DIRECT')
            groups = api.groups()
            self.assertIn('Select', groups)
            self.assertEqual(groups['Select']['all'], ['A', 'B', 'DIRECT'])
            self.assertIn('A', api.proxies())
            self.assertIn('B', api.proxies())
            api.select('Select', 'B')
            self.assertEqual(api.groups()['Select']['now'], 'B')
            record('T03-A-session.json', {
                'pid': host.pid, 'mixed_port': host.port, 'control_port': host.control_port,
                'instance_id': host.instance_id, 'version': version,
                'mode': api.configs()['mode'], 'rules': rules,
                'group_all': groups['Select']['all'], 'selected': 'B',
                'control_port_owner': core_host._loopback_listener_pid(host.control_port)})

    def test_close_only_selected_connection(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            api.load_config(service_config(host.port, 'MATCH,DIRECT'))
            echo = serve(LoopbackServer(('127.0.0.1', 0), EchoHandler))
            self.addCleanup(close_server, echo)
            origin = echo.server_address[1]
            connections = []
            try:
                for index in range(2):
                    sock = socket.create_connection(('127.0.0.1', host.port), timeout=3)
                    connections.append(sock)
                    sock.sendall(('CONNECT 127.0.0.1:{} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\n\r\n'
                                  .format(origin, origin)).encode('ascii'))
                    header = b''
                    while b'\r\n\r\n' not in header:
                        header += sock.recv(4096)
                    self.assertIn(b'200', header.splitlines()[0])
                    sock.sendall(b'hello' + str(index).encode('ascii'))
                    self.assertEqual(sock.recv(1024), b'hello' + str(index).encode('ascii'))
                first_port = connections[0].getsockname()[1]
                second_port = connections[1].getsockname()[1]
                first = wait_connection(api, first_port)
                second = wait_connection(api, second_port)
                self.assertIsNotNone(first)
                self.assertIsNotNone(second)
                self.assertNotEqual(first['id'], second['id'])
                closed_id = first['id']
                api.close_connection(closed_id)
                self.assertTrue(connection_gone(api, closed_id))
                surviving = api.connections().get('connections') or []
                self.assertTrue(any(item.get('id') == second['id'] for item in surviving))
                # The surviving tunnel still carries bytes in both directions.
                connections[1].sendall(b'still-alive')
                self.assertEqual(connections[1].recv(1024), b'still-alive')
                connections[0].settimeout(2.0)
                try:
                    closed = connections[0].recv(1024)
                except OSError:
                    closed = b''
                self.assertEqual(closed, b'')
                record('T03-A-close.json', {
                    'closed_id': closed_id, 'surviving_id': second['id'],
                    'closed_source_port': first_port, 'surviving_source_port': second_port,
                    'other_tunnel_transferred': True, 'surviving_count': len(surviving)})
            finally:
                for sock in connections:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def test_traffic_sample(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            sample = api.traffic()
            for key in ('up', 'down', 'upTotal', 'downTotal'):
                self.assertIsInstance(sample[key], (int, float))
            record('T03-A-traffic.json', {'sample': sample, 'pid': host.pid})

    def test_delay_with_local_mock_proxy(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            proxy = serve(LoopbackServer(('127.0.0.1', 0), Proxy204Handler))
            self.addCleanup(close_server, proxy)
            proxy.requests = []
            payload = '''mode: rule
mixed-port: {}
bind-address: 127.0.0.1
allow-lan: false
geo-auto-update: false
log-level: warning
dns:
  enable: false
tun:
  enable: false
profile:
  store-selected: false
proxies:
- name: A
  type: http
  server: 127.0.0.1
  port: {}
proxy-groups:
- name: Select
  type: select
  proxies:
  - A
rules:
- MATCH,Select
'''.format(host.port, proxy.server_address[1])
            api.load_config(payload)
            delay = api.delay('A', 'http://127.0.0.1:1/', timeout_ms=1000)
            self.assertIsInstance(delay, (int, float))
            self.assertGreaterEqual(delay, 0)
            self.assertGreaterEqual(len(proxy.requests), 1)
            record('T03-A-delay.json', {'delay_ms': delay, 'proxy_requests': len(proxy.requests)})

    def test_secret_and_port_change_between_starts(self):
        with workspace(self) as tmp:
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
            try:
                host.start()
                first = (host.control_secret, host.instance_id, host.control_port,
                         Path(host.directory).joinpath('instance.json').read_text(encoding='utf-8'))
                host.stop()
                host.start()
                second = (host.control_secret, host.instance_id, host.control_port,
                          Path(host.directory).joinpath('instance.json').read_text(encoding='utf-8'))
                self.assertGreaterEqual(len(first[0]), 32)
                self.assertNotEqual(first[0], second[0])
                self.assertNotEqual(first[1], second[1])
                for secret, _, _, metadata in (first, second):
                    self.assertNotIn(secret, metadata)
                record('T03-random-secret.json', {
                    'first_secret_length': len(first[0]), 'second_secret_length': len(second[0]),
                    'secrets_differ': first[0] != second[0],
                    'instances_differ': first[1] != second[1],
                    'metadata_has_secret': first[0] in first[3] or second[0] in second[3]})
            finally:
                host.stop()


@skip_without_candidate
class Security(unittest.TestCase):
    def start(self, tmp):
        host = core_host.CoreHost(
            str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
            work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
        host.start()
        self.addCleanup(host.stop)
        return host

    def test_missing_and_wrong_secret_fail(self):
        with workspace(self) as tmp:
            host = self.start(tmp)
            good = core_api.CoreAPI(host, timeout=4.0)
            self.assertEqual(good.version()['version'], 'v1.19.35')
            missing = core_api.CoreAPI(host, secret='', timeout=4.0)
            with self.assertRaises(core_api.ControllerAuthError):
                missing.version()
            wrong_key = 'wrong-secret-canary-t03'
            wrong = core_api.CoreAPI(host, secret=wrong_key, timeout=4.0)
            with self.assertRaises(core_api.ControllerAuthError) as raised:
                wrong.version()
            self.assertNotIn(wrong_key, str(raised.exception))
            record('T03-B-auth.json', {
                'missing_secret': 'ControllerAuthError', 'wrong_secret': 'ControllerAuthError',
                'wrong_secret_in_error': wrong_key in str(raised.exception),
                'correct_secret_works': True})

    def test_control_port_occupied_by_other_service(self):
        with workspace(self) as tmp:
            placeholder = counter()
            self.addCleanup(close_server, placeholder)
            taken = placeholder.server_address[1]
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(work), startup_timeout=8.0, stop_timeout=3.0)
            with patch.object(core_host.CoreHost, '_new_control_port',
                              lambda self, exclude: taken):
                with self.assertRaises(core_host.PortInUse) as raised:
                    host.start()
            self.assertFalse(host.running)
            self.assertFalse(host.last_pid and t02.pid_alive(host.last_pid))
            self.assertEqual(list(work.iterdir()) if work.exists() else [], [])
            self.assertIsNone(core_host._loopback_listener_pid(host.port) if host.port else None)
            self.assertEqual(placeholder.hits, [])
            record('T03-B-control-port.json', {
                'taken_control_port': taken, 'error': type(raised.exception).__name__,
                'placeholder_connections': len(placeholder.hits),
                'owned_process_alive': bool(host.last_pid and t02.pid_alive(host.last_pid)),
                'work_root_entries': list(work.iterdir()) if work.exists() else []})
            host.stop()

    def test_old_session_expires_after_crash_and_restart_reauths(self):
        with workspace(self) as tmp:
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
            try:
                host.start()
                first = core_api.CoreAPI(host, timeout=4.0)
                self.assertEqual(first.version()['version'], 'v1.19.35')
                old_pid = host.pid
                old_port = host.control_port
                old_secret = host.control_secret
                old_instance = host.instance_id
                self.assertTrue(t02.terminate_pid(old_pid, 9))
                self.assertTrue(t02.wait_gone(old_pid, 10.0))
                host.poll()
                placeholder = counter(('127.0.0.1', old_port))
                try:
                    with self.assertRaises(core_api.ControllerSessionExpired):
                        first.version()
                    self.assertEqual(placeholder.hits, [])
                finally:
                    close_server(placeholder)
                host.stop()
                host.start()
                second = core_api.CoreAPI(host, timeout=4.0)
                self.assertEqual(second.version()['version'], 'v1.19.35')
                self.assertNotEqual(host.control_secret, old_secret)
                self.assertNotEqual(host.instance_id, old_instance)
                with self.assertRaises(core_api.ControllerSessionExpired):
                    first.version()
                record('T03-B-crash-restart.json', {
                    'old_pid': old_pid, 'old_control_port': old_port,
                    'placeholder_connections': len(placeholder.hits),
                    'old_session': 'ControllerSessionExpired',
                    'new_pid': host.pid, 'new_control_port': host.control_port,
                    'new_instance_id': host.instance_id,
                    'new_secret_differs': host.control_secret != old_secret,
                    'new_control_port_differs': host.control_port != old_port,
                    'new_auth_works': True})
            finally:
                host.stop()

    def test_controller_version_mismatch_invalidates_identity(self):
        server = serve(FixtureServer(mode='wrongversion'))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=2.0)
        with self.assertRaises(core_api.ControllerIdentityError):
            api.version()
        record('T03-B-version.json', {'error': 'ControllerIdentityError',
                                      'expected': 'v1.19.35', 'actual': 'v0.0.0'})

    def test_malformed_response(self):
        server = serve(FixtureServer(mode='malformed'))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=2.0)
        with self.assertRaises(core_api.ControllerProtocolError):
            api.version()
        self.assertEqual(len(server.requests), 1)
        server.mode = 'normal'
        self.assertEqual(api.version()['version'], 'v1.19.35')
        self.assertEqual(len(server.requests), 2)
        record('T03-B-malformed.json', {'error': 'ControllerProtocolError',
                                        'recovered': True,
                                        'requests': len(server.requests)})

    def test_request_timeout(self):
        server = serve(FixtureServer(mode='slow', delay=1.0))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=0.2)
        with self.assertRaises(core_api.ControllerTimeout):
            api.version()
        record('T03-B-timeout.json', {'error': 'ControllerTimeout',
                                      'requests': len(server.requests)})

    def test_redirect_is_not_followed(self):
        target = counter()
        self.addCleanup(close_server, target)
        server = serve(FixtureServer(mode='redirect', target_port=target.server_address[1]))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=2.0)
        with self.assertRaises(core_api.ControllerProtocolError):
            api.version()
        time.sleep(0.1)
        self.assertEqual(target.hits, [])
        record('T03-B-redirect.json', {
            'error': 'ControllerProtocolError', 'target_connections': len(target.hits)})

    def test_write_timeout_reconciles_without_resending(self):
        server = serve(WriteServer(now='B', delay=1.0))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=0.2)
        self.assertIsNone(api.select('Select', 'B'))
        self.assertEqual(server.puts, 1)
        record('T03-B-write-reconcile.json', {
            'put_requests': server.puts,
            'requests': [list(item) for item in server.requests],
            'resolved_by_readback': True})

    def test_cancel_in_flight_request(self):
        server = serve(FixtureServer(mode='slow', delay=1.0))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        api = core_api.CoreAPI(host, timeout=3.0)
        result = {}

        def work():
            try:
                api.version()
            except Exception as exc:
                result['error'] = exc

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        self.assertTrue(server.started.wait(3.0))
        api.cancel()
        worker.join(3.0)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(result.get('error'), core_api.ControllerCancelled)
        record('T03-B-cancel.json', {'error': type(result.get('error')).__name__})

    def test_system_proxy_environment_is_not_used(self):
        sentinel = counter()
        self.addCleanup(close_server, sentinel)
        with workspace(self) as tmp:
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            env = {
                'HTTP_PROXY': 'http://127.0.0.1:{}'.format(sentinel.server_address[1]),
                'HTTPS_PROXY': 'http://127.0.0.1:{}'.format(sentinel.server_address[1]),
                'ALL_PROXY': 'http://127.0.0.1:{}'.format(sentinel.server_address[1]),
                'http_proxy': 'http://127.0.0.1:{}'.format(sentinel.server_address[1]),
            }
            with patch.dict(os.environ, env):
                self.assertEqual(api.version()['version'], 'v1.19.35')
            time.sleep(0.1)
            self.assertEqual(sentinel.hits, [])
            record('T03-B-no-system-proxy.json', {
                'control_port': host.control_port, 'sentinel_connections': len(sentinel.hits)})


@skip_without_candidate
class SessionBoundary(unittest.TestCase):
    def fixture(self):
        server = serve(FixtureServer(mode='normal'))
        self.addCleanup(close_server, server)
        host = FakeHost(server.server_address[1])
        return server, host, core_api.CoreAPI(host)

    def test_unused_session_expires_after_replacement(self):
        server, host, api = self.fixture()
        host.instance_id = 'another-generation'
        with self.assertRaises(core_api.ControllerSessionExpired):
            api.version()
        self.assertFalse(server.requests)

    def test_connected_owner_changed_before_auth(self):
        server, host, api = self.fixture()
        with patch.object(core_host, '_loopback_connection_pid', return_value=host.pid + 1):
            with self.assertRaises(core_api.ControllerIdentityError):
                api.version()
        self.assertTrue(server.started.wait(2))
        self.assertFalse(any(server.requests))

    def test_auth_timeout_does_not_reconcile_unsent_write(self):
        server, _, api = self.fixture()
        server.mode = 'slow'
        api.timeout = 0.2
        with self.assertRaises(core_api.ControllerTimeout) as failure:
            api.select('Select', 'B')
        self.assertFalse(failure.exception.info['write_attempted'])
        self.assertEqual(len(server.requests), 1)
        self.assertTrue(server.requests[0].startswith(b'GET /version '))

    def test_cancel_after_response_headers(self):
        server, _, api = self.fixture()
        server.release = threading.Event()
        server.mode = 'pending_body'
        reading = threading.Event()
        errors = []
        read = http.client.HTTPResponse.read

        def mark_read(response, *args):
            reading.set()
            return read(response, *args)

        def worker():
            try:
                api.version()
            except Exception as exc:
                errors.append(exc)

        with patch.object(http.client.HTTPResponse, 'read', mark_read):
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            try:
                self.assertTrue(reading.wait(2))
                api.cancel()
                thread.join(2)
                self.assertFalse(thread.is_alive())
            finally:
                server.release.set()
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], core_api.ControllerCancelled)
        server.mode = 'normal'
        self.assertEqual(api.version()['version'], 'v1.19.35')

    def test_connected_peer_checked_before_write(self):
        _, host, api = self.fixture()
        api.version()
        other = serve(FixtureServer(mode='normal'))
        self.addCleanup(close_server, other)

        def substitute_socket(connection):
            connection.sock = socket.create_connection(other.server_address, timeout=2)

        # Simulate a socket different from the listener verified in _prepare.
        with patch.object(http.client.HTTPConnection, 'connect', substitute_socket):
            with self.assertRaises(core_api.ControllerIdentityError):
                api.load_config('fixture-only')
        self.assertTrue(other.started.wait(2))
        self.assertEqual(sum(map(len, other.requests)), 0)
        with self.assertRaises(core_api.ControllerSessionExpired):
            api.version()

    def test_controller_replaced_at_connect(self):
        server, host, api = self.fixture()
        connect = http.client.HTTPConnection.connect

        def restart(connection):
            connect(connection)
            host.instance_id = 'different'

        with patch.object(http.client.HTTPConnection, 'connect', restart):
            with self.assertRaises(core_api.ControllerIdentityError):
                api.version()
        self.assertTrue(server.started.wait(2))
        self.assertFalse(any(server.requests))

    def test_engine_writes_reconcile_once(self):
        server = serve(WriteServer(delay=0.8))
        self.addCleanup(close_server, server)
        api = core_api.CoreAPI(FakeHost(server.server_address[1]), timeout=0.2)
        with self.assertRaises(core_api.ControllerTimeout) as failure:
            api('/configs?force=false', 'fixture-only')
        self.assertTrue(failure.exception.info.get('uncertain'))
        self.assertEqual(server.requests, [('GET', '/version'), ('PUT', '/configs?force=false'),
                                           ('GET', '/configs'), ('GET', '/rules')])
        with self.assertRaises(core_api.ControllerTimeout) as failure:
            api('/connections/keep', method='DELETE')
        self.assertTrue(failure.exception.info.get('uncertain'))
        self.assertEqual(server.requests[4:], [('DELETE', '/connections/keep'),
                                               ('GET', '/connections')])


class IndependentPath(unittest.TestCase):
    def start(self, tmp):
        host = core_host.CoreHost(
            str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
            work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
        host.start()
        self.addCleanup(host.stop)
        return host

    def test_old_adapters_fail_and_independent_engine_and_relay_work(self):
        with workspace(self) as tmp:
            root = Path(tmp)
            host = self.start(tmp)
            api = core_api.CoreAPI(host, timeout=4.0)
            config = root / 'config.yaml'
            config.write_text(service_config(host.port), encoding='utf-8')
            api.load_config(config.read_text(encoding='utf-8'))
            state_folder = root / 'state'
            runtime = engine.Runtime(state_folder, api, config, None)
            legacy_calls = []

            def old_adapter(*args, **kwargs):
                legacy_calls.append(1)
                raise RuntimeError('old adapter must not be called')

            with patch.object(control, 'call', old_adapter), \
                    patch.object(control, 'CONFIG', root / 'missing-verge.yaml'), \
                    patch.object(guard, 'Standby', old_adapter), \
                    patch.object(engine, 'LegacyRuntime', old_adapter):
                reply, state = engine.run({'action': 'read', 'rev': 0}, runtime=runtime)
                self.assertTrue(reply['ready'])
                self.assertEqual(reply['mode'], 'rule')
                saved, saved_state = engine.run(
                    {'action': 'save', 'rev': 0, 'type': 'http', 'server': '127.0.0.1',
                     'port': '39002', 'username': 'local', 'password': 'fixture'},
                    runtime=runtime)
                self.assertTrue(saved['profile']['hasPassword'])
                session = relay.create_session(runtime)
                relay_reply = asyncio.run(session.command({'action': 'read'}))
                asyncio.run(session.stop())
                self.assertTrue(relay_reply['ready'])
                self.assertEqual(relay_reply['mode'], 'rule')
            self.assertEqual(legacy_calls, [])
            record('T03-C-injection.json', {
                'legacy_calls': len(legacy_calls), 'engine_ready': reply['ready'],
                'engine_mode': reply['mode'], 'save_rev': saved['rev'],
                'relay_ready': relay_reply['ready'], 'relay_mode': relay_reply['mode'],
                'api_control_port': host.control_port})

    def test_unique_secret_is_absent_from_logs_args_and_errors(self):
        canary = 'rh-t03-canary-secret-7f3a9c1e2d4b6a8f'
        with workspace(self) as tmp:
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
            try:
                with patch.object(core_host.secrets, 'token_urlsafe', return_value=canary):
                    host.start()
                self.assertEqual(host.control_secret, canary)
                config_text = Path(host.config_path).read_text(encoding='utf-8')
                self.assertIn(canary, config_text)
                api = core_api.CoreAPI(host, timeout=4.0)
                self.assertEqual(api.version()['version'], 'v1.19.35')
                error_text = ''
                try:
                    api.select('NoSuchGroup', 'NoNode')
                except Exception as exc:
                    error_text = repr(exc) + str(exc) + json.dumps(
                        getattr(exc, 'info', {}), ensure_ascii=False, default=str)
                self.assertNotIn(canary, error_text)
                wrong = core_api.CoreAPI(host, secret='wrong-canary-input', timeout=4.0)
                try:
                    wrong.version()
                except Exception as exc:
                    self.assertNotIn(canary, repr(exc) + str(exc))
                time.sleep(0.2)
                log_text = Path(host.directory).joinpath('core.log').read_text(
                    encoding='utf-8', errors='replace')
                metadata = Path(host.directory).joinpath('instance.json').read_text(encoding='utf-8')
                description = json.dumps(host.describe(), ensure_ascii=False, default=str)
                command_line = process_command_line(host.pid)
                self.assertNotIn(canary, log_text)
                self.assertNotIn(canary, metadata)
                self.assertNotIn(canary, description)
                self.assertNotIn(canary, command_line)
                record('T03-C-secret.json', {
                    'secret_in_config': canary in config_text,
                    'secret_in_core_log': canary in log_text,
                    'secret_in_instance_metadata': canary in metadata,
                    'secret_in_describe': canary in description,
                    'secret_in_process_args': canary in command_line,
                    'secret_in_error': canary in error_text})
            finally:
                host.stop()


if __name__ == '__main__':
    unittest.main()
