"""Offline integration test. Supply an installed Mihomo executable explicitly.

Uses a private config directory, one fixed HTTP node and loopback only.
Never accesses the user's controller, subscription, credentials, or TUN.
"""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import control
import browser_proxy
import gateway


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class LocalProxy(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(4)
        # The fixed first hop and the fake authenticated home proxy share
        # one connection. Neither actually forwards data to the network.
        for _ in range(2):
            line = self.rfile.readline()
            if not line:
                return
            headers = http.client.parse_headers(self.rfile)
            target = line.split()[1]
            self.server.calls.append((target, 'Proxy-Authorization' in headers))
            self.wfile.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            if target != b'127.0.0.1:39002':
                break
        if self.rfile.readline().startswith((b'GET ', b'HEAD ')):
            self.wfile.write(b'HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n')


class LocalCore(unittest.TestCase):
    def api(self, path, payload=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.api_port, timeout=4)
        try:
            if payload is None:
                conn.request('GET', path)
            else:
                conn.request('PUT', path, json.dumps({'payload': payload}), {'Content-Type': 'application/json'})
            response = conn.getresponse()
            data = response.read()
            self.assertIn(response.status, (200, 204), data[:300])
            return json.loads(data) if data else None
        finally:
            conn.close()

    def check_path(self, proxy):
        proxy.calls.clear()
        with socket.create_connection(('127.0.0.1', self.mixed), timeout=4) as sock:
            sock.sendall(b'CONNECT 127.0.0.1:39003 HTTP/1.1\r\nHost: 127.0.0.1:39003\r\n\r\n')
            connect = http.client.HTTPResponse(sock)
            connect.begin()
            self.assertEqual(connect.status, 200)
            sock.sendall(b'GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
            response = http.client.HTTPResponse(sock)
            response.begin()
            self.assertEqual(response.status, 204)
        self.assertEqual(proxy.calls, [(b'127.0.0.1:39002', False), (b'127.0.0.1:39003', True)])
        proxy.calls.clear()
        self.api('/proxies/A/delay?timeout=3000&url=http%3A%2F%2F127.0.0.1%3A39003%2F')
        self.assertEqual(proxy.calls, [(b'127.0.0.1:39003', False)])

    async def check_independent(self, proxy):
        proxy.calls.clear()
        reader,writer=await browser_proxy.tunnel(vars(control),'blocked.invalid',443)
        try:
            writer.write(b'GET / HTTP/1.1\r\nHost: blocked.invalid\r\n\r\n')
            await writer.drain()
            self.assertIn(b'204',await asyncio.wait_for(reader.readline(),3))
            self.assertEqual(proxy.calls,[(b'127.0.0.1:39002',False),(b'blocked.invalid:443',True)])
        finally:
            writer.close()
            await writer.wait_closed()

    async def check_toggle(self, folder, proxy):
        # One running gateway. The ordinary request hits the subscription's
        # REJECT. The protected one must traverse both loopback hops.
        mode = folder/'browser-mode'
        with patch.multiple(gateway, MODE=mode, controller=vars(control)):
            async with await asyncio.start_server(gateway.serve,'127.0.0.1',0) as server:
                port = server.sockets[0].getsockname()[1]
                for value in ('strict-clash','off','strict-clash'):
                    mode.write_text(value)
                    proxy.calls.clear()
                    r,w=await asyncio.open_connection('127.0.0.1',port)
                    try:
                        w.write(b'CONNECT blocked.invalid:443 HTTP/1.1\r\nHost: blocked.invalid:443\r\n\r\n')
                        reply=await asyncio.wait_for(r.readuntil(b'\r\n\r\n'),4)
                        if b' 200 ' in reply:
                            w.write(b'GET / HTTP/1.1\r\nHost: blocked.invalid\r\n\r\n')
                            try: reply=await asyncio.wait_for(r.readline(),4)
                            except ConnectionResetError: reply=b''
                        if value=='off':
                            self.assertNotIn(b'204',reply)
                            self.assertEqual(proxy.calls,[])
                        else:
                            self.assertIn(b'204',reply)
                            self.assertEqual(proxy.calls,[(b'127.0.0.1:39002',False),(b'blocked.invalid:443',True)])
                    finally:
                        w.close()
                mode.unlink()

    def test_fixed_node(self):
        proxy = socketserver.ThreadingTCPServer(('127.0.0.1', 0), LocalProxy)
        proxy.calls = []
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.server_close)
        self.addCleanup(proxy.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name).resolve()
        self.api_port = free_port()
        self.mixed = free_port()
        config = folder/'config.yaml'
        (folder/'residential.json').write_text(json.dumps(dict(
            type='http', server='127.0.0.1', port=39002, username='local', password='fixture')))
        config.write_text(f"""mode: global
mixed-port: {self.mixed}
external-controller: 127.0.0.1:{self.api_port}
allow-lan: false
tun:
  enable: false
dns:
  enable: false
profile:
  store-selected: true
proxies:
- name: A
  server: 127.0.0.1
  port: {proxy.server_address[1]}
  type: http
proxy-groups:
- name: 原组
  type: select
  include-all: true
rules:
- DOMAIN,blocked.invalid,REJECT
- MATCH,原组
""", encoding='utf8')
        process = subprocess.Popen([str(core), '-d', str(folder), '-f', str(config)],
            cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.terminate)
        time.sleep(.75)
        self.assertIsNone(process.poll())
        with patch.multiple(control, call=self.api, RUNTIME=folder, CONFIG=config,
                            PREFERENCE=folder/'residential-mode'):
            self.assertEqual(control.select('read'), 'off')
            for policy, expected in [('rule','on'), ('global','global_on|原组')]:
                self.assertEqual(control.select(policy), expected)
                db = self.api('/proxies')['proxies']
                self.assertEqual(db['原组']['all'], ['A'])
                self.assertEqual(db['GLOBAL']['all'], ['DIRECT','REJECT','A','原组'])
                self.assertFalse(db['A']['dialer-proxy'])
                self.assertEqual(self.api('/configs')['mode'], 'rule')
                self.check_path(proxy)
                asyncio.run(self.check_independent(proxy))
                if policy=='rule':
                    asyncio.run(self.check_toggle(folder,proxy))
            (folder/'browser-mode').write_text('strict-clash')
            self.assertEqual(control.select('off'), 'browser_only')
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'REJECT')
            asyncio.run(self.check_independent(proxy))
            (folder/'browser-mode').write_text('off')
            self.assertEqual(control.select('refresh'), 'off')
            self.assertEqual(control.select('off'), 'off')
            self.assertEqual(self.api('/configs')['mode'], 'global')


if __name__=='__main__':
    if len(sys.argv)!=2 or not Path(sys.argv[1]).is_file():
        raise SystemExit('Supply the path of an installed Mihomo executable.')
    core = Path(sys.argv.pop()).resolve()
    unittest.main()
