"""Explicit opt-in only. Use a disposable offline Windows VM, never a daily account.

Set RH_SYSTEM_PROXY_REAL_TEST=ISOLATED_WINDOWS_OK and specify --confirm-isolated.
Uses the production transaction and its own verified Mihomo, never a third-party
listener. Run once per initial LAN state. Restore the VM snapshot if needed.
"""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import secrets
import socketserver
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'windows'))
import standalone
import system_proxy

ENV_GUARD = 'RH_SYSTEM_PROXY_REAL_TEST'
ENV_VALUE = 'ISOLATED_WINDOWS_OK'


class LoopbackFront(socketserver.StreamRequestHandler):
    """Answer only the test request. Never dial another host."""
    def handle(self):
        self.connection.settimeout(5)
        for _ in range(2):
            line = self.rfile.readline(4096).split()
            if len(line) != 3:
                return
            for _ in range(64):
                if self.rfile.readline(4096) in (b'\r\n', b''):
                    break
            if line[:2] == [b'CONNECT', b'rh-check.invalid:80']:
                self.wfile.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
                continue
            if line[0] != b'GET' or line[1] not in (self.server.path,
                                                   b'http://rh-check.invalid' + self.server.path):
                return
            self.server.seen.set()
            self.wfile.write(b'HTTP/1.1 200 OK\r\nContent-Length: 5\r\n'
                             b'Connection: close\r\n\r\nvia=A')
            return


def wininet_client(path):
    """Use the user's preconfigured WinINet settings, without a proxy override."""
    from ctypes import wintypes as w
    api = ct.WinDLL('wininet', use_last_error=True)
    api.InternetOpenW.argtypes = [w.LPCWSTR, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD]
    api.InternetOpenW.restype = w.HANDLE
    api.InternetOpenUrlW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                     w.DWORD, ct.c_size_t]
    api.InternetOpenUrlW.restype = w.HANDLE
    api.InternetReadFile.argtypes = [w.HANDLE, ct.c_void_p, w.DWORD, ct.POINTER(w.DWORD)]
    api.InternetCloseHandle.argtypes = [w.HANDLE]
    session = api.InternetOpenW('RelayHarbor-T07', 0, None, None, 0)
    if not session:
        return 1
    req = None
    try:
        req = api.InternetOpenUrlW(session, 'http://rh-check.invalid' + path,
                                   None, 0, 0x80000000 | 0x04000000 | 0x00200000 |
                                   0x00080000 | 0x00040000 | 0x00000200, 0)
        if not req:
            return 1
        data = ct.create_string_buffer(16)
        size = w.DWORD()
        body = bytearray()
        while api.InternetReadFile(req, data, len(data), ct.byref(size)):
            if not size.value:
                return 0 if body == b'via=A' else 1
            body.extend(data.raw[:size.value])
            if len(body) > 5:
                break
        return 1
    finally:
        if req:
            api.InternetCloseHandle(req)
        api.InternetCloseHandle(session)


def follow_system(path, port):
    # Fresh process for each round, so there is no cached client proxy session.
    result = subprocess.run([sys.executable, '-I', '-B', '-S', str(Path(__file__).resolve()),
                             '--confirm-isolated', '--client', path.decode('ascii')],
                            timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    return result.returncode == 0


def exercise(s, data_dir, args, evidence, client):
    original = s.proxy_ctl.query()
    evidence['original'] = system_proxy.safe_summary(original)
    if original['restricted'] or not original['supported'] or s.proxy_ctl.path.exists():
        raise RuntimeError('Refused: policy or existing recovery record. Check repair first.')
    with socketserver.ThreadingTCPServer(('127.0.0.1', 0), LoopbackFront) as server:
        server.daemon_threads = True
        server.seen = threading.Event()
        server.path = b'/unavailable'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            config = data_dir / 'loopback.yaml'
            config.write_text('proxies:\n- {name: A, type: http, server: 127.0.0.1, port: %d}\n'
                              'rules:\n- MATCH,A\n' % server.server_address[1], encoding='utf8')
            if s.import_local(config)['error']:
                raise RuntimeError('Local fixture import failed.')
            for _ in range(args.rounds):
                before = s.proxy_ctl.query()
                if not system_proxy.same_exact(original, before):
                    raise RuntimeError('External change before takeover.')
                state = s.connect(args.port, takeover='system')
                if not state['systemProxy']['confirmRequired'] or not system_proxy.same_exact(
                        s._proxy_pending['original'], original):
                    raise RuntimeError('Confirmation unavailable or snapshot changed.')
                state = s.proxy_confirm()
                if not state['systemProxy']['applied']:
                    evidence['confirmation_status'] = state['systemProxy']['status']
                    raise RuntimeError('Takeover not confirmed.')
                probe = {'applied': True}
                changed = None
                evidence['cycles'].append(probe)
                try:
                    server.seen.clear()
                    server.path = b'/' + secrets.token_hex(16).encode('ascii')
                    probe['client_ok'] = client(server.path, state['port'])
                    probe['front_seen'] = server.seen.is_set()
                    if not probe['client_ok'] or not probe['front_seen']:
                        raise RuntimeError('Local front did not receive the system client probe.')
                    probe['via_A'] = True
                    if args.hold_seconds:
                        print('External-change test window open.', flush=True)
                        time.sleep(args.hold_seconds)
                    if args.expect_external:
                        changed = s.proxy_ctl.query()
                finally:
                    result = s.disconnect()
                    after = s.proxy_ctl.query()
                    probe['after'] = system_proxy.safe_summary(after)
                    probe['restored_exact'] = system_proxy.same_exact(original, after)
                    probe['external_preserved'] = (changed is not None and
                        result['systemProxy']['status'] == 'external' and
                        system_proxy.same_exact(changed, after))
                    probe['disconnected'] = not result['connected']
                if args.expect_external:
                    if not probe['external_preserved'] or not probe['disconnected']:
                        raise RuntimeError('External value preservation not verified.')
                    return
                if (result['error'] or not probe['disconnected'] or
                        not probe['restored_exact'] or s.proxy_ctl.path.exists()):
                    raise RuntimeError('Stopped: external change or restoration not confirmed.')
        finally:
            server.shutdown()
            thread.join()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=0, help='free port for the owned core')
    parser.add_argument('--data-dir')
    parser.add_argument('--confirm-isolated', action='store_true')
    parser.add_argument('--repair-only', action='store_true')
    parser.add_argument('--expect-external', action='store_true')
    parser.add_argument('--hold-seconds', type=int, default=0, choices=range(61))
    parser.add_argument('--rounds', type=int, default=1, choices=range(1, 11))
    parser.add_argument('--evidence')
    parser.add_argument('--client', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if (os.name != 'nt' or os.environ.get(ENV_GUARD) != ENV_VALUE or not args.confirm_isolated):
        print('Refused: isolated Windows confirmation and environment guard required.')
        return 2
    if args.client:
        import re
        return wininet_client(args.client) if re.fullmatch('/[0-9a-f]{32}', args.client) else 2
    if not args.data_dir or not 0 <= args.port <= 65535:
        return 2
    if args.expect_external and (args.rounds != 1 or not args.hold_seconds or args.repair_only):
        return 2
    root = Path(args.data_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not args.repair_only and any(root.iterdir()):
        print('Refused: use an empty, dedicated test folder.')
        return 2
    output = Path(args.evidence).resolve() if args.evidence else root / 'results.json'
    if output.exists() or output.suffix.lower() != '.json':
        print('Refused: choose a new .json evidence file.')
        return 2
    core = ROOT / 'build/offline/mihomo/mihomo-windows-amd64-v1.exe'
    if not core.exists():
        core = standalone.default_core_path()
    s = standalone.StandaloneSession(core, data_root=root,
                                     system_proxy_adapter=system_proxy.WinInetSystemProxy())
    report = {'cycles': [], 'passed': False, 'client': 'WinINet preconfigured'}
    try:
        if args.repair_only:
            state = s.repair_system_proxy()
            report['repair'] = state['systemProxy']['status']
            report['passed'] = not state['error'] and not state['systemProxy']['repairRequired']
        else:
            exercise(s, root, args, report, follow_system)
            report['passed'] = True
    except Exception as exc:
        report['failure'] = str(exc) if type(exc) is RuntimeError else type(exc).__name__
    finally:
        s.close()
        report['record_present'] = s.proxy_ctl.path.exists()
        rendered = json.dumps(report, ensure_ascii=True, indent=2)
        print(rendered)
        with output.open('x', encoding='utf8') as f:
            f.write(rendered)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
