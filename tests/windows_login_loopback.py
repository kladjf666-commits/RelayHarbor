"""Edge + isolated Mihomo. Test only a synthetic OAuth-style redirect on loopback."""
import http.server
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import loopback as lab

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
import control
import routing


class Callback(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        if self.path!='/callback?code=fixture&state=test':
            self.send_error(404)
            return
        self.server.seen.set()
        self.send_response(200)
        self.send_header('Content-Type','text/html')
        self.end_headers()
        self.wfile.write(b'<html><body>callback-ok</body></html>')


class Login(unittest.TestCase):
    api=lab.LocalCore.api

    def test_legacy_edge_resolver(self):
        # Compare the exact old resolver rule with the loopback-only correction.
        # No controller or working proxy is involved in this test.
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as stub, \
                http.server.ThreadingHTTPServer(('127.0.0.1',0),Callback) as server:
            stub.bind(('127.0.0.1',0))
            server.seen=threading.Event()
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                for label,suffix in [('legacy',''),('fixed',', EXCLUDE localhost')]:
                    server.seen.clear()
                    result=subprocess.run([str(edge),'--headless=new','--no-first-run','--disable-sync',
                        '--disable-background-networking','--disable-extensions','--disable-component-update',
                        '--no-default-browser-check','--disable-gpu','--disable-quic',
                        '--proxy-server=http://127.0.0.1:'+str(stub.getsockname()[1]),
                        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'+suffix,
                        '--user-data-dir='+str(Path(tmp)/label),'--dump-dom',
                        f'http://localhost:{server.server_address[1]}/callback?code=fixture&state=test'],
                        capture_output=True,timeout=22,creationflags=subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(server.seen.is_set(),label=='fixed')
                    self.assertEqual(b'ERR_NAME_NOT_RESOLVED' in result.stdout+result.stderr,label=='legacy')
                    if label=='fixed':
                        self.assertIn(b'callback-ok',result.stdout)
            finally:
                server.shutdown()

    def check_dns(self,port):
        # Query only the independent core, with a loopback-only upstream.
        q=bytes.fromhex('123401000001000000000000')+b'\x09localhost\x00\x00\x01\x00\x01'
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            s.settimeout(2)
            s.sendto(q,('127.0.0.1',port))
            response=s.recv(1024)
        self.assertEqual(response[:2],q[:2])
        self.assertEqual(response[-4:],socket.inet_aton('127.0.0.1'),response.hex())

    def test_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.api_port,mixed=lab.free_port(),lab.free_port()
            dns=lab.free_port()
            with http.server.ThreadingHTTPServer(('127.0.0.1',0),Callback) as server:
                server.seen=threading.Event()
                port=server.server_address[1]
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                # No working front. A successful callback must stay on the machine.
                base=f"""mode: rule
external-controller: 127.0.0.1:{self.api_port}
mixed-port: {mixed}
allow-lan: false
geo-auto-update: false
profile:
  store-selected: true
dns:
  enable: true
  enhanced-mode: fake-ip
  listen: 127.0.0.1:{dns}
  use-hosts: true
  nameserver:
  - 127.0.0.1:{lab.free_port()}
tun:
  enable: false
proxies:
- name: Front
  type: http
  server: 127.0.0.1
  port: {lab.free_port()}
proxy-groups:
- name: Select
  type: select
  proxies:
  - Front
rules:
- MATCH,Select
"""
                cfg=root/'config.yaml'
                cfg.write_text(base,encoding='utf8')
                proc=subprocess.Popen([str(core),'-d',str(root),'-f',str(cfg)],cwd=root,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    time.sleep(.8)
                    self.assertIsNone(proc.poll())
                    control.PREFIX=routing.TAG
                    db=self.api('/proxies')['proxies']
                    exit_node=dict(type='http',server='127.0.0.1',port=lab.free_port(),udp=False)
                    apps=[dict(policy='residential',path=str(edge),adapter='process')]
                    for case in ('default','rule','global','unlisted'):
                        with self.subTest(case=case):
                            server.seen.clear()
                            opts=[]
                            if case!='default':
                                entry=control.new_listener()
                                candidate=routing.compile_policy(base,db,exit_node,'global' if case=='global' else 'rule',
                                                                 [] if case=='unlisted' else apps,listener=entry)
                                self.api('/configs?force=false',candidate)
                                self.assertTrue(routing.callback_loaded(self.api('/rules')['rules'],base,entry))
                                self.check_dns(dns)
                                opts=[f'--proxy-server=http://127.0.0.1:{mixed}','--proxy-bypass-list=<-loopback>']
                            result=subprocess.run([str(edge),'--headless=new','--no-first-run','--disable-sync',
                                '--disable-background-networking','--disable-extensions','--no-default-browser-check',
                                '--disable-component-update','--disable-gpu','--disable-breakpad',
                                '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
                                '--user-data-dir='+str(root/('profile-'+case)),*opts,'--dump-dom',
                                f'http://localhost:{port}/callback?code=fixture&state=test'],
                                capture_output=True,timeout=22,creationflags=subprocess.CREATE_NO_WINDOW)
                            print(case,'reached callback:',server.seen.is_set(),'exit:',result.returncode,flush=True)
                            self.assertTrue(server.seen.is_set() and b'callback-ok' in result.stdout)
                finally:
                    server.shutdown()
                    proc.terminate()
                    proc.wait(timeout=6)


if __name__=='__main__':
    edge=Path(sys.argv.pop()).resolve(strict=True)
    if sys.argv[-1]=='--edge-only':
        sys.argv[-1]='Login.test_legacy_edge_resolver'
    else:
        core=Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
