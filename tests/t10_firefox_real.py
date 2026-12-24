"""Opt-in Windows real Firefox check for the standalone dedicated Firefox entry.

Requires a local Firefox executable and the local candidate Mihomo core; no
downloads, no installed profile and no system proxy are used. The browser uses
a disposable profile created under a temporary directory and an in-memory test
configuration. Run from the repository root:

  python -B -X utf8 tests\\t10_firefox_real.py <mihomo.exe> <firefox.exe>
"""
import http.server
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
if os.name != 'nt':
    raise SystemExit('This opt-in browser check requires Windows.')
import test_standalone as t05
import test_t06 as t06
import standalone
import firefox_binding


def managed(profile):
    keys = firefox_binding.preferences(0)
    values = {}
    for line in (profile / 'prefs.js').read_bytes().splitlines():
        match = firefox_binding.LINE.fullmatch(line)
        if match and match[1].decode() in keys:
            key = match[1].decode()
            assert key not in values, key
            values[key] = json.loads(match[2])
    return values


class Firefox:
    def __init__(self, browser, profile, home):
        self.browser = Path(browser)
        self.process = None
        self.profile = Path(profile)
        self.home = Path(home)
        self.port = t05.free_port()
        self.seq = 0
        prefs = {
            'marionette.port': self.port, 'remote.prefs.recommended': False,
            'browser.startup.page': 0, 'browser.startup.homepage': 'about:blank',
            'browser.shell.checkDefaultBrowser': False,
            'browser.aboutwelcome.enabled': False,
            'browser.newtabpage.enabled': False,
            'browser.newtabpage.activity-stream.feeds.telemetry': False,
            'app.update.auto': False, 'app.update.enabled': False,
            'app.update.background.enabled': False,
            'app.update.url': '', 'app.update.url.override': '',
            'extensions.update.enabled': False,
            'extensions.systemAddon.update.enabled': False,
            'extensions.getAddons.cache.enabled': False,
            'extensions.blocklist.enabled': False,
            'media.gmp-manager.updateEnabled': False,
            'media.gmp-provider.enabled': False, 'media.gmp-manager.url': '',
            'browser.safebrowsing.malware.enabled': False,
            'browser.safebrowsing.phishing.enabled': False,
            'browser.safebrowsing.downloads.enabled': False,
            'browser.search.update': False,
            'network.captive-portal-service.enabled': False,
            'network.connectivity-service.enabled': False,
            'network.prefetch-next': False, 'network.predictor.enabled': False,
            'network.dns.disableIPv6': True,
            'network.dns.native-is-localhost': True,
            'browser.region.network.url': '',
            'geo.provider.network.url': '',
            'geo.enabled': False,
            'network.http.speculative-parallel-limit': 0,
            'dom.security.https_first': False,
            'dom.security.https_only_mode': False,
            'datareporting.policy.dataSubmissionEnabled': False,
            'toolkit.telemetry.enabled': False,
            'services.settings.server': 'data:,',
            'browser.startup.firstrunSkipsHomepage': True,
            'browser.sessionstore.resume_from_crash': False,
        }
        self.original = ''.join(
            f'user_pref("{k}", {json.dumps(v)});\n' for k, v in prefs.items()).encode()
        (self.profile / 'user.js').write_bytes(self.original)
        (self.profile / 'prefs.js').write_bytes(
            b'user_pref("network.proxy.type", 0);\n'
            b'user_pref("network.proxy.socks", "prior.invalid");\n'
            b'user_pref("relayharbor.fixture.keep", 42);\n')

    def recv(self):
        size = b''
        while True:
            part = self.stream.read(1)
            if not part:
                raise EOFError()
            if part == b':':
                break
            size += part
        return json.loads(self.stream.read(int(size)))

    def command(self, name, args=None):
        self.seq += 1
        data = json.dumps([0, self.seq, name, args or {}]).encode()
        self.client.sendall(str(len(data)).encode() + b':' + data)
        reply = self.recv()
        if reply[2]:
            raise ValueError(reply[2]['error'])
        return reply[3]

    def launch(self):
        env = dict(os.environ, APPDATA=str(self.home), LOCALAPPDATA=str(self.home),
                   MOZ_HEADLESS='1', MOZ_AUTOMATION='1',
                   MOZ_CRASHREPORTER_DISABLE='1',
                   MOZ_DISABLE_NONLOCAL_CONNECTIONS='1',
                   MOZ_DISABLE_AUTO_SAFE_MODE='1', MOZ_MARIONETTE='1')
        self.process = subprocess.Popen(
            [str(self.browser), '-headless', '-no-remote', '-new-instance', '-profile',
             str(self.profile), '-marionette', 'about:blank'],
            cwd=self.browser.parent, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 20
        while True:
            try:
                self.client = socket.create_connection(('127.0.0.1', self.port), timeout=12)
                break
            except ConnectionRefusedError:
                if self.process.poll() is not None or time.monotonic() >= deadline:
                    raise
        self.stream = self.client.makefile('rb')
        if self.recv().get('applicationType') != 'gecko':
            raise RuntimeError('unexpected Marionette greeting')
        result = self.command('WebDriver:NewSession', {'acceptInsecureCerts': True})
        if not result['capabilities'].get('acceptInsecureCerts'):
            raise RuntimeError('insecure test certificate capability missing')
        self.command('WebDriver:SetTimeouts', {'pageLoad': 9000})

    def visit(self, url):
        self.command('WebDriver:Navigate', {'url': 'about:blank'})
        try:
            self.command('WebDriver:Navigate', {'url': url})
            return self.command('WebDriver:GetTitle')['value']
        except ValueError as exc:
            return str(exc)

    def end(self):
        if not self.process:
            return
        try:
            self.command('Marionette:Quit', {'flags': ['eForceQuit']})
        except Exception:
            pass
        try:
            if hasattr(self, 'stream'):
                self.stream.close()
            if hasattr(self, 'client'):
                self.client.close()
        except Exception:
            pass
        try:
            self.process.wait(timeout=7)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(5)
        self.process = None


class OriginHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.records.append(self.path)
        body = b'<!doctype html><title>RH-T10-FIREFOX</title>'
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Origin:
    def __init__(self):
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), OriginHandler)
        self.httpd.daemon_threads = True
        self.httpd.records = []
        self.port = self.httpd.server_address[1]
        self.records = self.httpd.records
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def run(core, browser):
    core = Path(core).resolve(strict=True)
    browser = Path(browser).resolve(strict=True)
    if browser.name.lower() != 'firefox.exe':
        raise SystemExit('Please pass the local firefox.exe path.')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        origin = Origin()
        cert = root / 'fixture.crt'
        key = root / 'fixture.key'
        cert.write_text(t06.GOOD_CERT, encoding='ascii')
        key.write_text(t06.GOOD_KEY, encoding='ascii')
        https = t06.MockHTTPSServer(cert, key)
        https.routes['/secure'] = (200, b'<!doctype html><title>RH-T10-FIREFOX</title>',
                                   {'Content-Type': 'text/html; charset=utf-8'})
        target_port = origin.port
        https_port = https.port
        front_a = t05.StaticServer(t06.T06ForwardHandler, marker='A')
        home = t05.StaticServer(t06.T06ForwardHandler, marker='H')
        home.target_port = target_port
        home.echo_port = https_port
        front_a.target_port = target_port
        front_a.echo_port = home.server_address[1]
        for server in (front_a, home):
            t05.start_server(server)
        profile = root / 'profile.default'
        profile.mkdir()
        other = root / 'other.profile'
        other.mkdir()
        fx = Firefox(browser, profile, root)
        other_home = root / 'other-home'
        other_home.mkdir()
        second = Firefox(browser, other, other_home)
        original = managed(profile)
        yaml = root / 'browser.yaml'
        yaml.write_text(
            'proxies:\n'
            '- {name: A, type: http, server: 127.0.0.1, port: %d}\n'
            '- {name: B, type: http, server: 127.0.0.1, port: %d}\n'
            'proxy-groups:\n'
            '- {name: 原始, type: select, proxies: [B]}\n'
            'rules:\n- DOMAIN,d.test,DIRECT\n- MATCH,原始\n' %
            (front_a.server_address[1], front_a.server_address[1]), encoding='utf-8')
        data_root = root / 'data'
        session = standalone.StandaloneSession(
            core, t05.CANDIDATE_SHA256, t05.CANDIDATE_VERSION, data_root=data_root,
            fetcher=t06.NoNetworkFetcher())
        try:
            assert session.import_local(yaml)['status'] == 'imported'
            assert session.set_front('A')['error'] == ''
            assert session.save_residential({'type': 'http', 'server': '127.0.0.1',
                'port': home.server_address[1], 'username': 'homeuser',
                'password': 'fixture-pass'})['error'] == ''
            state = session.save_app(str(browser), 'residential', directory=str(profile))
            assert state['error'] == '', state['error']
            fx.launch()
            http_url = 'http://blocked.invalid:%d/http-test' % target_port
            https_url = 'https://blocked.invalid:%d/secure' % https_port
            def check(phase, allowed):
                for url, hits in ((http_url, origin.records), (https_url, https.requests)):
                    uri = url + '?phase=' + phase
                    path = '/' + uri.rsplit('/', 1)[1]
                    title = fx.visit(uri)
                    assert (title == 'RH-T10-FIREFOX') == allowed, phase
                    assert hits.count(path) == int(allowed), phase
                print(phase, 'HTTP + HTTPS', 'passed via proxy' if allowed else 'zero hits')

            check('before', False)
            assert session.set_residential(True, 'global')['error'] == ''
            state = session.connect(0)
            assert state['connected'], state.get('error')
            assert state['firefox']['verified'], state['firefox']
            check('enabled', True)
            assert any(r['uri'].endswith(':%s' % home.server_address[1]) for r in front_a.requests)
            assert any(r['method'] == 'CONNECT' for r in home.requests)
            # Same executable, separate profile, local direct positive control.
            second.launch()
            counts = (len(front_a.requests), len(home.requests))
            for scheme, port, path in [('http', target_port, '/other'), ('https', https_port, '/secure')]:
                url = '%s://127.0.0.1:%d%s?profile=other' % (scheme, port, path)
                assert second.visit(url) == 'RH-T10-FIREFOX'
            assert counts == (len(front_a.requests), len(home.requests))
            second.end()
            assert managed(other) == original
            other_prefs = (other / 'prefs.js').read_bytes()
            print('other profile direct HTTP + HTTPS OK')
            assert session.save_app(str(browser), 'default')['error']
            assert session.state()['firefox']['bound']
            assert session.set_residential(False)['error'] == ''
            check('disabled', False)
            assert session.set_residential(True, 'rule')['error'] == ''
            check('recovered', True)
            assert session.disconnect()['connected'] is False
            # Close browser before unbinding (exclusive profile lock).
            fx.end()
            before = (profile / 'prefs.js').read_bytes()
            assert managed(profile)['network.proxy.type'] == 1
            state = session.save_app(str(browser), 'default')
            assert state['error'] == '', state['error']
            assert (profile / 'user.js').read_bytes() == fx.original
            assert managed(profile) == original, set(original) ^ set(managed(profile))
            after = (profile / 'prefs.js').read_bytes()
            def unrelated(data):
                for line in data.splitlines(keepends=True):
                    match = firefox_binding.LINE.fullmatch(line)
                    if not match or match[1].decode() not in firefox_binding.preferences(0):
                        yield line
            assert list(unrelated(before)) == list(unrelated(after))
            assert b'user_pref("relayharbor.fixture.keep", 42);' in after
            assert (other / 'prefs.js').read_bytes() == other_prefs
            assert (other / 'user.js').read_bytes() == second.original
            print('T10 real Firefox HTTP/HTTPS bind, block, recover and unbind OK')
        finally:
            second.end()
            try:
                fx.end()
            except Exception:
                pass
            session.close()
            https.close()
            origin.close()
            for server in (front_a, home):
                try:
                    server.close()
                except Exception:
                    pass


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('Usage: python tests\\t10_firefox_real.py <mihomo.exe> <firefox.exe>')
    run(sys.argv[1], sys.argv[2])
