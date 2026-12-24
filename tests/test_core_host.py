"""T02 process ownership tests. Uses only local candidate/fixture binaries and loopback."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'windows') not in sys.path:
    sys.path.insert(0, str(ROOT / 'windows'))
import core_host

CANDIDATE = Path(os.environ.get(
    'RH_TEST_CORE', str(ROOT / 'build' / 'offline' / 'mihomo' / 'mihomo-windows-amd64-v1.exe')))
CANDIDATE_SHA256 = os.environ.get(
    'RH_TEST_CORE_SHA256',
    '91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292').lower()
CANDIDATE_VERSION = os.environ.get('RH_TEST_CORE_VERSION', 'v1.19.35')
CANDIDATE_ZIP = Path(os.environ.get(
    'RH_TEST_CORE_ZIP',
    str(ROOT / 'build' / 'offline' / 'mihomo' / 'mihomo-windows-amd64-v1-v1.19.35.zip')))
CANDIDATE_ZIP_SHA256 = '41c6bb95874d4975a4438e7afbebbb148cfc3167bf81d421a7243ceb9a338962'
EVIDENCE = os.environ.get('RH_TEST_EVIDENCE')
CREATE_NO_WINDOW = 0x08000000
PROCESS_SYNCHRONIZE = 0x00100000
PROCESS_TERMINATE = 0x0001
WAIT_TIMEOUT = 0x00000102

CANDIDATE_PRESENT = CANDIDATE.is_file()
skip_without_candidate = unittest.skipUnless(
    CANDIDATE_PRESENT, 'official independent Mihomo candidate is not present')

if os.name == 'nt':
    _KERNEL32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _KERNEL32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    _KERNEL32.OpenProcess.restype = ctypes.c_void_p
    _KERNEL32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _KERNEL32.WaitForSingleObject.restype = ctypes.c_uint32
    _KERNEL32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _KERNEL32.TerminateProcess.restype = ctypes.c_int
    _KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
    _KERNEL32.CloseHandle.restype = ctypes.c_int
else:
    _KERNEL32 = None


def record(name, data):
    if not EVIDENCE:
        return
    folder = Path(EVIDENCE)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open('w', encoding='utf-8', newline='\n') as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write('\n')


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def free_port():
    # These fixtures start mixed listeners. Sequential TCP bind(0) results
    # can all be in one long Windows UDP exclusion range.
    for _ in range(64):
        port = 49152 + secrets.randbelow(16384)
        try:
            core_host._port_free(port)
        except core_host.PortInUse:
            continue
        return port
    raise RuntimeError('No free TCP/UDP loopback port for the test')


class FixturePorts(unittest.TestCase):
    def test_udp_exclusion_uses_an_independent_candidate(self):
        with patch.object(secrets, 'randbelow', side_effect=[2375, 7000]), \
                patch.object(core_host, '_probe_bind') as check:
            check.side_effect = [None, core_host.PortInUse('UDP reserved'), None, None]
            self.assertEqual(free_port(), 56152)
            self.assertEqual([item.args for item in check.call_args_list],
                             [(p, kind) for p in (51527, 56152)
                              for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM)])


def listening(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.2):
            return True
    except OSError:
        return False


def wait_listening(port, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if listening(port):
            return True
        time.sleep(0.05)
    return listening(port)


def wait_not_listening(port, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not listening(port):
            return True
        time.sleep(0.05)
    return not listening(port)


def pid_alive(pid):
    if os.name != 'nt' or _KERNEL32 is None or not pid:
        return False
    handle = _KERNEL32.OpenProcess(PROCESS_SYNCHRONIZE, False, int(pid))
    if not handle:
        return False
    try:
        return _KERNEL32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
    finally:
        _KERNEL32.CloseHandle(handle)


def wait_gone(pid, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.05)
    return not pid_alive(pid)


def terminate_pid(pid, code=9):
    if os.name != 'nt' or _KERNEL32 is None or not pid:
        return False
    handle = _KERNEL32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
    if not handle:
        return False
    try:
        return bool(_KERNEL32.TerminateProcess(handle, int(code)))
    finally:
        _KERNEL32.CloseHandle(handle)


def stop_process(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass


class DenyOrigin(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.calls.append(1)
        try:
            self.request.recv(1024)
            self.request.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n')
        except OSError:
            pass


def deny_probe(proxy_port, origin_port):
    origin = socketserver.ThreadingTCPServer(('127.0.0.1', 0), DenyOrigin)
    origin.daemon_threads = True
    origin.calls = []
    thread = threading.Thread(target=origin.serve_forever, daemon=True)
    thread.start()
    try:
        target = '127.0.0.1:{}'.format(origin.server_address[1])
        request = ('GET http://{}/probe HTTP/1.1\r\nHost: {}\r\nConnection: close\r\n\r\n'
                   .format(target, target)).encode('ascii')
        with socket.create_connection(('127.0.0.1', proxy_port), timeout=4) as sock:
            sock.sendall(request)
            sock.settimeout(4)
            response = sock.recv(4096)
        time.sleep(0.1)
        return {'first_line': response.splitlines()[0].decode('ascii', 'replace') if response else '',
                'response_bytes': len(response), 'origin_connections': len(origin.calls),
                'origin_port': origin.server_address[1], 'proxy_port': proxy_port}
    finally:
        origin.shutdown()
        origin.server_close()


def write_config(directory, port):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'config.yaml'
    with path.open('x', encoding='utf-8', newline='\n') as handle:
        handle.write(core_host.minimal_config(port))
    return path


FAKE_SOURCE = r'''
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text.RegularExpressions;
using System.Threading;

class Fixture {
    static int Main(string[] args) {
        string name = Path.GetFileNameWithoutExtension(
            Environment.GetCommandLineArgs()[0]).ToLowerInvariant();
        if (Array.IndexOf(args, "-v") >= 0) {
            Console.WriteLine("Mihomo Meta v1.19.35 windows amd64 fixture");
            return 0;
        }
        string config = null;
        for (int i = 0; i < args.Length - 1; i++) {
            if (args[i] == "-f") config = args[i + 1];
        }
        if (name.Contains("exit")) return 7;
        if (name.Contains("hang") || config == null) {
            Thread.Sleep(Timeout.Infinite);
            return 0;
        }
        int port = 0;
        foreach (string line in File.ReadAllLines(config)) {
            Match match = Regex.Match(line, @"^\s*mixed-port:\s*(\d+)");
            if (match.Success) port = int.Parse(match.Groups[1].Value);
        }
        if (port <= 0) return 8;
        TcpListener listener = new TcpListener(IPAddress.Loopback, port);
        listener.Start();
        Thread.Sleep(Timeout.Infinite);
        return 0;
    }
}
'''


class MinimalConfig(unittest.TestCase):
    def test_mixed_port_checks_udp_and_retries_automatic_choice(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as held:
            held.bind(('127.0.0.1', 0))
            with self.assertRaises(core_host.PortInUse):
                core_host._port_free(held.getsockname()[1])
        with patch.object(core_host.secrets, 'randbelow', wraps=core_host.secrets.randbelow) as sample, \
                patch.object(core_host, '_probe_bind',
                             side_effect=[core_host.PortInUse('udp'), None]) as probe:
            chosen = core_host.CoreHost._new_port(None)
            sample.assert_called_with(16384)
            self.assertEqual(probe.call_count, 2)
            probe.assert_called_with(chosen, socket.SOCK_DGRAM)

    def test_loopback_deny_only(self):
        text = core_host.minimal_config(23456)
        self.assertIn('mode: rule', text)
        self.assertIn('mixed-port: 23456', text)
        self.assertIn('bind-address: 127.0.0.1', text)
        self.assertIn('allow-lan: false', text)
        self.assertIn('geo-auto-update: false', text)
        self.assertIn('tun:\n  enable: false', text)
        self.assertIn('  - MATCH,REJECT', text)
        for forbidden in ('external-controller', 'secret', 'proxies:', 'proxy-providers',
                          'subscription', 'http://', 'https://'):
            self.assertNotIn(forbidden, text)
        with self.assertRaises(ValueError):
            core_host.minimal_config(0)
        record('config.json', {'checks': ['loopback', 'deny', 'no-controller', 'no-providers'],
                               'port': 23456})

    def test_invalid_constructor_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(core_host.CoreError):
                core_host.CoreHost('relative.exe', '0' * 64, 'v1.19.35', work_root=str(root))
            with self.assertRaises(core_host.CoreError):
                core_host.CoreHost(str(root / 'x.exe'), '0' * 64, 'v1.19.35', work_root='relative')
            with self.assertRaises(core_host.CoreError):
                core_host.CoreHost(str(root / 'x.exe'), 'not-a-hash', 'v1.19.35', work_root=str(root))
            with self.assertRaises(core_host.CoreError):
                core_host.CoreHost(str(root / 'x.exe'), '0' * 64, '', work_root=str(root))
            with self.assertRaises(core_host.CoreError):
                core_host.CoreHost(str(root / 'x.exe'), '0' * 64, 'v1.19.35', work_root=str(root),
                                   port=70000)


@unittest.skipUnless(CANDIDATE_PRESENT and CANDIDATE_ZIP.is_file(),
                     'official candidate ZIP and EXE are not staged')
class CandidateMaterial(unittest.TestCase):
    def test_zip_hash_and_embedded_exe(self):
        digest = sha256(CANDIDATE_ZIP)
        self.assertEqual(digest, CANDIDATE_ZIP_SHA256)
        with zipfile.ZipFile(CANDIDATE_ZIP) as archive:
            self.assertIn('mihomo-windows-amd64-v1.exe', archive.namelist())
            member = archive.read('mihomo-windows-amd64-v1.exe')
        self.assertEqual(hashlib.sha256(member).hexdigest(), CANDIDATE_SHA256)
        info = core_host.verify_binary(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION)
        self.assertEqual(info.architecture, 'amd64')
        self.assertIn(CANDIDATE_VERSION.lstrip('v'), info.version)
        record('candidate.json', {
            'zip': str(CANDIDATE_ZIP), 'zip_sha256': digest,
            'exe': str(CANDIDATE), 'exe_sha256': CANDIDATE_SHA256,
            'exe_in_zip_sha256': hashlib.sha256(member).hexdigest(),
            'version': info.version, 'architecture': info.architecture})


class MissingAndInvalid(unittest.TestCase):
    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / 'cores'
            host = core_host.CoreHost(
                str(root / 'absent.exe'), '0' * 64, 'v1.19.35', work_root=str(work))
            with self.assertRaises(core_host.CoreMissing):
                host.start()
            self.assertFalse(work.exists())
            self.assertIsNone(host.last_pid)
            host.stop()
            record('T02-B-missing.json', {
                'error': 'CoreMissing', 'work_root_created': work.exists(),
                'last_pid': host.last_pid})

    @skip_without_candidate
    def test_wrong_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(CANDIDATE), '0' * 64, CANDIDATE_VERSION, work_root=str(work))
            with self.assertRaises(core_host.CoreHashMismatch) as raised:
                host.start()
            self.assertEqual(raised.exception.info.get('actual'), CANDIDATE_SHA256)
            self.assertFalse(work.exists())
            host.stop()
            record('T02-B-hash.json', {
                'error': 'CoreHashMismatch', 'expected': '0' * 64,
                'actual': CANDIDATE_SHA256, 'work_root_created': work.exists()})

    @skip_without_candidate
    def test_wrong_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, 'v0.0.0', work_root=str(work))
            with self.assertRaises(core_host.CoreVersionMismatch) as raised:
                host.start()
            self.assertIn('Mihomo Meta v1.19.35', raised.exception.info.get('actual', ''))
            self.assertFalse(work.exists())
            host.stop()
            record('T02-B-version.json', {
                'error': 'CoreVersionMismatch', 'expected': 'v0.0.0',
                'actual': raised.exception.info.get('actual'), 'work_root_created': work.exists()})


class Lifecycle(unittest.TestCase):
    @skip_without_candidate
    def test_ten_start_stop_cycles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / 'cores'
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(work), startup_timeout=8.0, stop_timeout=3.0)
            host.stop()  # stop before start is harmless
            cycles = []
            for index in range(1, 11):
                try:
                    host.start()
                except Exception as exc:
                    self.fail('cycle {} start failed: {!r}; port={}; last_pid={}; info={!r}'
                              .format(index, exc, host.port, host.last_pid,
                                      getattr(exc, 'info', {})))
                pid, port = host.pid, host.port
                info = host.describe()
                self.assertTrue(host.running)
                self.assertIsNotNone(pid)
                self.assertIsNotNone(port)
                self.assertNotEqual(info['process_handle'], None)
                self.assertNotEqual(info['job_handle'], None)
                self.assertTrue(listening(port))
                self.assertEqual(core_host._loopback_listener_pid(port), pid)
                directory = Path(info['directory'])
                metadata = json.loads((directory / 'instance.json').read_text(encoding='utf-8'))
                self.assertEqual(metadata['pid'], pid)
                self.assertEqual(metadata['port'], port)
                self.assertEqual(metadata['host_pid'], os.getpid())
                self.assertEqual(metadata['phase'], 'running')
                self.assertTrue((directory / 'config.yaml').is_file())
                self.assertIn('MATCH,REJECT', (directory / 'config.yaml').read_text(encoding='utf-8'))
                host.stop()
                self.assertFalse(host.running)
                self.assertTrue(wait_gone(pid, 10.0), 'process survived stop')
                self.assertTrue(wait_not_listening(port, 10.0), 'port survived stop')
                self.assertFalse(directory.exists(), 'instance directory survived stop')
                host.stop()  # repeated stop has no side effects
                self.assertFalse(host.running)
                self.assertFalse(pid_alive(pid))
                self.assertFalse(listening(port))
                left = sorted(item.name for item in work.iterdir()) if work.exists() else []
                self.assertEqual(left, [])
                cycles.append({
                    'cycle': index, 'instance_id': info['instance_id'], 'pid': pid,
                    'port': port, 'process_handle': info['process_handle'],
                    'job_handle': info['job_handle'], 'directory': str(directory),
                    'stopped': True, 'process_gone': True, 'port_closed': True,
                    'repeat_stop_safe': True, 'leftover_entries': left})
            record('T02-A.json', {
                'core': str(CANDIDATE), 'sha256': CANDIDATE_SHA256,
                'version': CANDIDATE_VERSION, 'count': len(cycles), 'cycles': cycles,
                'after_cycles_entries': sorted(item.name for item in work.iterdir()) if work.exists() else []})

    @skip_without_candidate
    def test_port_in_use_does_not_touch_placeholder(self):
        placeholder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        placeholder.bind(('127.0.0.1', 0))
        placeholder.listen(5)
        port = placeholder.getsockname()[1]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp) / 'cores'
                host = core_host.CoreHost(
                    str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                    work_root=str(work), port=port)
                with self.assertRaises(core_host.PortInUse):
                    host.start()
                with socket.create_connection(('127.0.0.1', port), timeout=1):
                    pass
                self.assertIsNone(host.last_pid)
                self.assertIsNone(host.pid)
                self.assertFalse(work.exists())
                record('T02-B-port.json', {
                    'error': 'PortInUse', 'port': port, 'placeholder_listening': True,
                    'core_pid': host.last_pid, 'work_root_created': work.exists()})
                host.stop()
        finally:
            placeholder.close()

    @skip_without_candidate
    def test_same_name_process_is_not_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            placeholder_port = free_port()
            placeholder_dir = root / 'placeholder'
            placeholder_config = write_config(placeholder_dir, placeholder_port)
            placeholder = subprocess.Popen(
                [str(CANDIDATE), '-d', str(placeholder_dir), '-f', str(placeholder_config)],
                cwd=str(placeholder_dir), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW)
            host = None
            try:
                self.assertTrue(wait_listening(placeholder_port, 8.0), 'placeholder did not listen')
                host = core_host.CoreHost(
                    str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                    work_root=str(root / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
                host.start()
                host_pid, host_port = host.pid, host.port
                self.assertNotEqual(host_port, placeholder_port)
                host.stop()
                self.assertIsNone(placeholder.poll(), 'same-name placeholder was terminated')
                self.assertTrue(pid_alive(placeholder.pid), 'same-name placeholder is gone')
                self.assertTrue(wait_listening(placeholder_port, 2.0),
                                'same-name placeholder port disappeared')
                record('T02-B-same-name.json', {
                    'placeholder_pid': placeholder.pid, 'placeholder_port': placeholder_port,
                    'placeholder_name': CANDIDATE.name, 'owned_pid': host_pid,
                    'owned_port': host_port, 'placeholder_alive_after_stop': True})
            finally:
                if host is not None:
                    try:
                        host.stop()
                    except Exception:
                        pass
                stop_process(placeholder)

    @skip_without_candidate
    def test_auto_port_bind_conflict_retries(self):
        blocked = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocked.bind(('127.0.0.1', 0))  # bound but not listening
        blocked_port = blocked.getsockname()[1]
        next_port = free_port()
        with tempfile.TemporaryDirectory() as tmp:
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(Path(tmp) / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
            ports = iter([blocked_port, next_port])
            host._new_port = lambda: next(ports)
            try:
                host.start()
                self.assertEqual(host.port, next_port)
                self.assertTrue(listening(next_port))
                self.assertTrue(pid_alive(host.pid))
                record('T02-impl-auto-port-retry.json', {
                    'blocked_port': blocked_port, 'used_port': next_port,
                    'attempts': 2, 'running': host.running})
            finally:
                host.stop()
                blocked.close()

    @skip_without_candidate
    def test_auto_port_taken_by_listener(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as other:
            other.bind(('127.0.0.1', 0))
            other.listen()
            taken = other.getsockname()[1]
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
                                      work_root=work)
            self.assertEqual(core_host._loopback_listener_pid(taken), os.getpid())
            choose = host._new_port
            failed_pids = []

            def raced_port():
                if not work.exists():
                    return taken
                self.assertEqual(list(work.iterdir()), [])
                return choose()

            abort = host._abort_start

            def capture_abort():
                failed_pids.append(host.last_pid)
                abort()

            with patch.object(host, '_new_port', raced_port), \
                    patch.object(host, '_abort_start', capture_abort), host:
                self.assertEqual(len(failed_pids), 1)
                self.assertIsNotNone(failed_pids[0])
                self.assertFalse(pid_alive(failed_pids[0]))
                self.assertNotEqual(host.port, taken)
                self.assertEqual(core_host._loopback_listener_pid(host.port), host.pid)
                pid, port = host.pid, host.port
                self.assertEqual(len(list(work.iterdir())), 1)
            self.assertEqual(list(work.iterdir()), [])
            self.assertFalse(pid_alive(pid))
            self.assertIsNone(core_host._loopback_listener_pid(port))
            self.assert_foreign_listener_untouched(other)
            record('T02-B-auto-listener.json', {'taken': taken, 'used': port, 'pid': pid,
                                                'first_pid': failed_pids[0], 'cleaned': True})

    @skip_without_candidate
    def test_explicit_port_taken_after_preflight(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as other:
            work = Path(tmp) / 'cores'
            port = free_port()
            host = core_host.CoreHost(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
                                      work_root=work, port=port)
            check = core_host._port_free

            def claim_after_check(candidate):
                check(candidate)
                other.bind(('127.0.0.1', candidate))
                other.listen()

            try:
                with patch.object(core_host, '_port_free', claim_after_check):
                    with self.assertRaises(core_host.PortInUse):
                        host.start()
                self.assertIsNotNone(host.last_pid)
                self.assertFalse(pid_alive(host.last_pid))
                self.assertFalse(host.running)
                self.assertEqual(list(work.iterdir()), [])
                self.assert_foreign_listener_untouched(other)
                record('T02-B-explicit-listener.json', {'port': port, 'pid': host.last_pid,
                                                        'error': 'PortInUse', 'cleaned': True})
            finally:
                host.stop()

    def assert_foreign_listener_untouched(self, other):
        self.assertEqual(core_host._loopback_listener_pid(other.getsockname()[1]), os.getpid())
        other.setblocking(False)
        with self.assertRaises(BlockingIOError):
            conn, _ = other.accept()
            conn.close()

    @skip_without_candidate
    def test_owner_table_unavailable_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(CANDIDATE, CANDIDATE_SHA256, CANDIDATE_VERSION,
                                      work_root=work)
            try:
                with patch.object(core_host, '_get_tcp_table', return_value=5):
                    with self.assertRaises(core_host.CoreLaunchError) as failure:
                        host.start()
                self.assertEqual(failure.exception.info['winerror'], 5)
                self.assertIsNotNone(host.last_pid)
                self.assertFalse(pid_alive(host.last_pid))
                self.assertIsNone(core_host._loopback_listener_pid(host.port))
                self.assertEqual(list(work.iterdir()), [])
            finally:
                host.stop()

    @skip_without_candidate
    def test_unexpected_exit_is_observable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = core_host.CoreHost(
                str(CANDIDATE), CANDIDATE_SHA256, CANDIDATE_VERSION,
                work_root=str(root / 'cores'), startup_timeout=8.0, stop_timeout=3.0)
            host.start()
            pid, port = host.pid, host.port
            directory = Path(host.directory)
            try:
                self.assertTrue(terminate_pid(pid, 9), 'could not terminate owned core')
                code = host.wait(timeout=5.0)
                self.assertEqual(code, 9)
                self.assertFalse(host.running)
                self.assertTrue(wait_not_listening(port, 10.0))
                self.assertTrue(wait_gone(pid, 10.0))
                host.stop()
                self.assertFalse(directory.exists())
                record('T02-impl-unexpected-exit.json', {
                    'pid': pid, 'port': port, 'exit_code': code, 'running': host.running,
                    'port_closed': True, 'cleanup': True})
            finally:
                try:
                    host.stop()
                except Exception:
                    pass


class FakeCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt':
            raise unittest.SkipTest('Windows process management is required')
        csc = (Path(os.environ.get('WINDIR', 'C:\\Windows')) / 'Microsoft.NET'
               / 'Framework64' / 'v4.0.30319' / 'csc.exe')
        if not csc.is_file():
            raise unittest.SkipTest('local .NET Framework compiler unavailable')
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        source = root / 'fixture.cs'
        source.write_text(FAKE_SOURCE, encoding='utf-8')
        base = root / 'rh-base.exe'

        def compile_exe(target, platform):
            result = subprocess.run(
                [str(csc), '/nologo', '/optimize+', '/target:exe',
                 '/platform:' + platform, '/codepage:65001', '/utf8output',
                 '/r:System.dll', '/out:' + str(target), str(source)],
                capture_output=True, timeout=120, creationflags=CREATE_NO_WINDOW)
            if result.returncode != 0:
                raise RuntimeError('fixture compilation failed: ' + result.stdout.decode('utf-8', 'replace'))

        compile_exe(base, 'x64')
        cls.hang = root / 'rh-hang.exe'
        cls.exit = root / 'rh-exit.exe'
        shutil.copyfile(base, cls.hang)
        shutil.copyfile(base, cls.exit)
        cls.x86 = root / 'rh-x86.exe'
        compile_exe(cls.x86, 'x86')
        cls.hashes = {path: sha256(path) for path in (cls.hang, cls.exit, cls.x86)}

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_startup_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(self.hang), self.hashes[self.hang], 'v1.19.35',
                work_root=str(work), startup_timeout=0.5, stop_timeout=2.0)
            with self.assertRaises(core_host.StartTimeout) as raised:
                host.start()
            pid, port = host.last_pid, host.port
            self.assertIsNotNone(pid)
            self.assertTrue(wait_gone(pid, 5.0), 'timed-out fixture process remained')
            self.assertTrue(wait_not_listening(port, 5.0))
            host.stop()
            left = sorted(item.name for item in work.iterdir()) if work.exists() else []
            self.assertEqual(left, [])
            record('T02-B-timeout.json', {
                'error': type(raised.exception).__name__, 'pid': pid, 'port': port,
                'process_gone': True, 'port_closed': True, 'leftover_entries': left})

    def test_early_exit_classification(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(self.exit), self.hashes[self.exit], 'v1.19.35',
                work_root=str(work), startup_timeout=2.0, stop_timeout=2.0)
            with self.assertRaises(core_host.CoreExited) as raised:
                host.start()
            self.assertEqual(raised.exception.returncode, 7)
            pid = host.last_pid
            if pid:
                self.assertTrue(wait_gone(pid, 5.0))
            left = sorted(item.name for item in work.iterdir()) if work.exists() else []
            self.assertEqual(left, [])
            record('T02-B-early-exit.json', {
                'error': type(raised.exception).__name__, 'returncode': raised.exception.returncode,
                'pid': pid, 'leftover_entries': left})

    def test_wrong_architecture(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / 'cores'
            host = core_host.CoreHost(
                str(self.x86), self.hashes[self.x86], 'v1.19.35', work_root=str(work))
            with self.assertRaises(core_host.CoreArchitectureMismatch):
                host.start()
            self.assertFalse(work.exists())
            self.assertIsNone(host.last_pid)
            record('T02-B-architecture.json', {
                'error': 'CoreArchitectureMismatch', 'fixture': 'runs x86 build',
                'work_root_created': work.exists()})


@skip_without_candidate
class HostKilled(unittest.TestCase):
    def test_forced_host_exit_reclaims_only_owned_child(self):
        helper = ROOT / 'tests' / 'core_host_helper.py'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_file = root / 'state.json'
            host_process = subprocess.Popen(
                [sys.executable, '-B', '-S', '-X', 'utf8', str(helper), str(CANDIDATE),
                 CANDIDATE_SHA256, CANDIDATE_VERSION, str(root / 'cores'), str(state_file)],
                cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            placeholder = None
            placeholder_dir = root / 'placeholder'
            placeholder_config = None
            core_pid = core_port = None
            try:
                deadline = time.monotonic() + 15.0
                while not state_file.exists() and time.monotonic() < deadline:
                    if host_process.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertTrue(state_file.exists(), 'test host did not announce state')
                state = json.loads(state_file.read_text(encoding='utf-8'))
                self.assertEqual(state.get('phase'), 'running', state)
                self.assertEqual(state['host_pid'], host_process.pid)
                core_pid, core_port = state['pid'], state['port']
                host_pid = state['host_pid']
                self.assertEqual(state['owned_core_parent_pid'], host_process.pid)
                self.assertTrue(state['in_own_job'])
                self.assertEqual(core_host._loopback_listener_pid(core_port), core_pid)
                self.assertTrue(pid_alive(host_pid))
                self.assertTrue(pid_alive(core_pid))
                self.assertTrue(wait_listening(core_port, 2.0))
                deny = deny_probe(core_port, None)
                self.assertEqual(deny['origin_connections'], 0)
                self.assertFalse(deny['first_line'].startswith('HTTP/1.1 2'))
                # Choose after the host and probes have opened their own sockets.
                placeholder_port = free_port()
                placeholder_config = write_config(placeholder_dir, placeholder_port)
                placeholder = subprocess.Popen(
                    [str(CANDIDATE), '-d', str(placeholder_dir), '-f', str(placeholder_config)],
                    cwd=str(placeholder_dir), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW)
                self.assertTrue(wait_listening(placeholder_port, 8.0),
                                'placeholder failed to listen, exit={}'.format(placeholder.poll()))
                self.assertEqual(core_host._loopback_listener_pid(placeholder_port), placeholder.pid)
                placeholder_pid = placeholder.pid
                process_handle = state.get('process_handle')
                job_handle = state.get('job_handle')
                self.assertIsNotNone(process_handle)
                self.assertIsNotNone(job_handle)
                directory = Path(state['directory'])
                self.assertTrue(directory.is_dir())

                host_process.kill()  # TerminateProcess: simulate a crashed host.
                host_process.wait(timeout=10.0)
                self.assertTrue(wait_gone(core_pid, 10.0),
                                'owned core survived forced host termination')
                self.assertTrue(wait_not_listening(core_port, 10.0),
                                'owned core port survived forced host termination')
                self.assertIsNone(placeholder.poll(), 'unrelated same-name process was terminated')
                self.assertTrue(pid_alive(placeholder_pid), 'unrelated placeholder is gone')
                self.assertTrue(wait_listening(placeholder_port, 2.0),
                                'unrelated placeholder port disappeared')
                record('T02-C.json', {
                    'host_pid': host_pid, 'owned_core_pid': core_pid,
                    'owned_core_parent_pid': state.get('owned_core_parent_pid'),
                    'in_own_job': state['in_own_job'],
                    'owner': state.get('owner'),
                    'owned_core_port': core_port, 'process_handle': process_handle,
                    'job_handle': job_handle, 'instance_directory': str(directory),
                    'placeholder_pid': placeholder_pid, 'placeholder_port': placeholder_port,
                    'placeholder_name': CANDIDATE.name,
                    'deny_request': deny, 'host_forced_result': host_process.returncode,
                    'owned_process_gone': True, 'owned_port_closed': True,
                    'placeholder_alive': True, 'placeholder_port_listening': True,
                    'instance_directory_after_crash': directory.exists()})
            finally:
                if host_process.poll() is None:
                    host_process.kill()
                    try:
                        host_process.wait(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        pass
                if core_pid and pid_alive(core_pid):
                    terminate_pid(core_pid, 1)
                stop_process(placeholder)
                if placeholder_config is not None and placeholder_config.exists():
                    placeholder_config.unlink()


if __name__ == '__main__':
    unittest.main()
