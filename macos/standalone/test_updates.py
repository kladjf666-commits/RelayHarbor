"""Release checks on the built app. No public network or real account is used."""
from contextlib import ExitStack
import socket
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

RES = Path(sys.argv.pop(1)).resolve() / 'Contents/Resources'
sys.path.insert(0, str(RES))
import backend
import app_updates as updates
import fixtures


def release(tag, **fields):
    return {'tag_name': tag, 'draft': False, 'prerelease': False, **fields}


class Checks(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.checks = updates.Updates(self.root, True)
        self.assertTrue(self.checks.allowed)

    def finish(self, checks=None, core=None):
        checks = checks or self.checks
        for thread, _ in checks.jobs.values():
            thread.join(5)
            self.assertFalse(thread.is_alive())
        checks.tick(core, True)
        return checks.view()

    def test_stable_numeric_only(self):
        body = [release('mac-1.9'), release('mac-1.10'), release('windows-5.0'), release('android-9.1'),
                release('mac-99.0', prerelease=True), release('mac-9.0', draft=True),
                release('mac-11.9/test'), release('mac-9.7-beta'), {'tag_name': 'mac-8.0'}, None]
        self.assertEqual(updates.latest(json.dumps(body)), '1.10')
        self.assertEqual(updates.version('1.0.0'), updates.version('1.0'))
        for raw in [b'{}', b'[]', b'broken', b'[null]']:
            with self.assertRaises(ValueError):
                updates.latest(raw)

    def test_two_paths_independent(self):
        for direct, proxy, expected in [('', '1.2', '1.2'), ('1.3', '', '1.3'), ('1.3', '1.2', '1.3'),
                                        ('1.1', '1.4', '1.4'), ('', '', '')]:
            with self.subTest(direct=direct, proxy=proxy):
                checks = updates.Updates(self.root, True)
                checks.release = ''
                checks.success = checks.checked = 0
                with patch.object(updates, 'fetch', side_effect=lambda core: proxy if core else direct) as get:
                    checks.begin()
                    checks.begin(object(), paired=True)
                    state = self.finish(checks)
                    self.assertEqual(get.call_count, 2)
                    self.assertEqual(state['available'], expected)
                    self.assertEqual(state['failed'], not expected)
                    self.assertEqual(state['due'] - state['checked'], updates.DAY if expected else updates.RETRY)

    def test_due_relaunch_cancel_and_manual(self):
        with patch.object(updates, 'fetch', return_value='1.2') as get:
            self.checks.tick(None, False)
            get.assert_not_called()
            self.checks.begin()
            state = self.finish()
            checks = updates.Updates(self.root, True)
            self.assertEqual(checks.view(), state)
            with patch.object(updates.time, 'time', return_value=state['due'] - 1):
                checks.tick(None, True)
                self.assertEqual(get.call_count, 1)
            owner = object()
            with patch.object(updates.time, 'time', return_value=state['due']):
                checks.tick(owner, True)
                self.finish(checks, owner)
                get.assert_called_with(owner)
            get.return_value = '2.0'
            checks.begin(owner)
            checks.cancel(proxy_only=True)
            self.assertFalse(checks.jobs)
            self.assertEqual(checks.view()['available'], '1.2')

    def client(self, port):
        core = backend.Core(self.root, RES / 'mihomo', (RES / 'mihomo.sha256').read_text().strip(),
                            RES / 'check-socket')
        c = backend.Client(core, threading.Event(), backend.Catalog(self.root, RES / 'catalog-vault', os.urandom(32)))
        self.stack.callback(c.browser.close)
        self.stack.callback(c.disconnect)
        self.assertFalse(c.updates.allowed)
        c.updates = self.checks
        path = self.root / 'fixture.yaml'
        path.write_text(json.dumps({'proxies': [dict(name='Front', type='http', server='127.0.0.1', port=port)],
                                    'rules': ['MATCH,Front']}))
        c.import_source(str(path), 'local')
        return c

    def test_failure_does_not_block_proxy_or_reconnect(self):
        c = self.client(61616)
        with patch.object(updates, 'fetch', side_effect=ConnectionError) as get:
            for n in (2, 4):
                c.handle(dict(action='connect'))
                self.assertTrue(self.finish(core=c.core)['failed'])
                self.assertEqual(get.call_count, n)
                self.assertTrue(c.core.running)
                c.handle(dict(action='disconnect'))
            c.handle(dict(action='automation', options=dict(updates=False)))
            c.handle(dict(action='connect'))
            self.assertEqual(get.call_count, 4)
            c.handle(dict(action='check-updates'))
            self.finish(core=c.core)
            get.assert_called_with(c.core)
            self.assertEqual(get.call_count, 5)

    def test_verified_tls_before_and_after(self):
        paths = []
        class Page(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_GET(self):
                paths.append((self.path, self.headers['Host']))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps([release('mac-1.2')]).encode())
        class Front(fixtures.DelayFront):
            def do_CONNECT(self):
                if self.path != 'page.test:443':
                    return self.send_error(403)
                self.server.accepted += 1
                self.send_response(200)
                self.end_headers()
                fixtures.relay_page(self.connection, self.server)
        page = self.stack.enter_context(fixtures.local_server(Page, fixtures.certificate(self.root)))
        front = self.stack.enter_context(fixtures.local_server(Front))
        front.page = page
        c = self.client(front.server_port)
        trust = ssl.create_default_context(cafile=str(self.root / 'ca.pem'))
        original = socket.create_connection
        def direct(address, *args, **kwargs):
            if address == ('page.test', 443):
                address = ('127.0.0.1', page.server_port)
            return original(address, *args, **kwargs)
        with patch.object(updates, 'HOST', 'page.test'), patch.object(ssl, 'create_default_context', return_value=trust), \
                patch.object(socket, 'create_connection', side_effect=direct):
            c.handle(dict(action='connect'))
            self.assertEqual(self.finish(core=c.core)['available'], '1.2')
            self.assertEqual(front.accepted, 1)
            self.assertEqual(paths, [(updates.PATH, 'page.test')] * 2)


if __name__ == '__main__':
    unittest.main()
