"""Real, headless Firefox against a disposable, loopback-only two-hop fixture.

Both executables must already exist. No external fixture, WebDriver installation,
system certificate, system proxy, installed profile or live controller is used.
"""
import asyncio
import base64
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
from pathlib import Path
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
if '--packaged' in sys.argv:
    sys.argv.remove('--packaged')
    bundle=Path(__file__).resolve().parents[1]/'build'/os.environ.get('RH_TEST_BUNDLE','RelayHarbor')
    modules=('browser_proxy','control','firefox_binding','routing','engine','strict','relay','guard')
    for name in modules:
        if not (bundle/(name+'.py')).is_file():
            raise SystemExit('Missing packaged module: '+name)
    sys.path.insert(0,str(bundle))
    import relay
    assert all(Path(sys.modules[name].__file__).parent==bundle for name in modules)
    print('Verified packaged modules:',len(modules))
from windows_routes_loopback import Routes, lab, control, router, Engine
from relay import Session
from firefox_binding import ProfileError


def tls_context(root):
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'blocked.invalid')])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
          .add_extension(x509.SubjectAlternativeName([x509.DNSName('blocked.invalid')]),False)
          .sign(key,hashes.SHA256()))
    pem=root/'fixture.pem'
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM)+key.private_bytes(
        serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(pem))
    return ctx


class FakeChain(socketserver.StreamRequestHandler):
    """Terminates both CONNECTs locally. Never opens an upstream socket."""
    def handle(self):
        self.connection.settimeout(5)
        try:
            if not self.rfile.readline().startswith(b'CONNECT 127.0.0.1:39002 '):
                return
            http.client.parse_headers(self.rfile)
            self.wfile.write(b'HTTP/1.1 200 OK\r\n\r\n')
            line=self.rfile.readline().split()
            if len(line)!=3 or line[0]!=b'CONNECT':
                return
            target=line[1]
            auth=http.client.parse_headers(self.rfile).get('Proxy-Authorization','')
            if (auth!='Basic '+base64.b64encode(b'local:fixture').decode() or
                    self.server.reject or not target.startswith((b'direct.invalid:',b'blocked.invalid:'))):
                self.server.denied+=1
                self.wfile.write(b'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n')
                return
            self.wfile.write(b'HTTP/1.1 200 OK\r\n\r\n')
            sock=self.connection
            if target.startswith(b'blocked.invalid:'):
                sock=self.server.ctx.wrap_socket(sock,server_side=True)
            with sock, sock.makefile('rb') as reader:
                req=reader.readline().split()
                if not req:
                    return
                headers=http.client.parse_headers(reader)
                if headers.get('Proxy-Authorization'):
                    self.server.leak=True
                self.server.calls.append((target,req[1]))
                body=b'<!doctype html><title>RH-RESIDENTIAL</title><link rel="icon" href="data:,">'
                sock.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
        except (OSError,ValueError):
            return


class Firefox:
    def __init__(self, profile, home):
        self.process=None
        self.profile=profile
        self.home=home
        self.port=lab.free_port()
        self.seq=0
        prefs={
            'marionette.port':self.port,'remote.prefs.recommended':False,
            'browser.startup.page':0,'browser.startup.homepage':'about:blank',
            'browser.shell.checkDefaultBrowser':False,'browser.aboutwelcome.enabled':False,
            'browser.newtabpage.enabled':False,'browser.newtabpage.activity-stream.feeds.telemetry':False,
            'app.update.auto':False,'app.update.enabled':False,'app.update.background.enabled':False,
            'app.update.url':'','app.update.url.override':'','extensions.update.enabled':False,
            'extensions.systemAddon.update.enabled':False,'extensions.getAddons.cache.enabled':False,
            'extensions.blocklist.enabled':False,'media.gmp-manager.updateEnabled':False,
            'media.gmp-provider.enabled':False,'media.gmp-manager.url':'',
            'browser.safebrowsing.malware.enabled':False,'browser.safebrowsing.phishing.enabled':False,
            'browser.safebrowsing.downloads.enabled':False,'browser.search.update':False,
            'network.captive-portal-service.enabled':False,'network.connectivity-service.enabled':False,
            'network.prefetch-next':False,'network.predictor.enabled':False,
            'network.dns.localDomains':'direct.invalid,blocked.invalid',
            'network.dns.disableIPv6':True,'network.http.speculative-parallel-limit':0,
            'dom.security.https_first':False,'dom.security.https_only_mode':False,
            'datareporting.policy.dataSubmissionEnabled':False,'toolkit.telemetry.enabled':False,
            'services.settings.server':'data:,','browser.startup.firstrunSkipsHomepage':True,
            'browser.sessionstore.resume_from_crash':False,
        }
        self.original=''.join(f'user_pref("{k}", {json.dumps(v)});\n' for k,v in prefs.items()).encode()
        (profile/'user.js').write_bytes(self.original)
        (profile/'prefs.js').write_bytes(b'user_pref("network.proxy.type", 0);\n')

    def recv(self):
        size=b''
        while True:
            part=self.stream.read(1)
            if not part:
                raise EOFError()
            if part==b':':
                break
            size+=part
        return json.loads(self.stream.read(int(size)))

    def command(self,name,args=None):
        self.seq+=1
        data=json.dumps([0,self.seq,name,args or {}]).encode()
        self.client.sendall(str(len(data)).encode()+b':'+data)
        reply=self.recv()
        if reply[2]:
            raise ValueError(reply[2]['error'])
        return reply[3]

    def launch(self):
        env=dict(os.environ,APPDATA=str(self.home),LOCALAPPDATA=str(self.home),
                 MOZ_HEADLESS='1',MOZ_AUTOMATION='1',MOZ_CRASHREPORTER_DISABLE='1',
                 MOZ_DISABLE_NONLOCAL_CONNECTIONS='1',MOZ_DISABLE_AUTO_SAFE_MODE='1',
                 MOZ_MARIONETTE='1')
        # Helper processes may outlive Firefox and keep their working directory locked.
        self.process=subprocess.Popen([str(browser),'-headless','-no-remote','-profile',
            str(self.profile),'-marionette','about:blank'],cwd=browser.parent,env=env,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        # The initial local connection blocks until Marionette is accepting.
        time.sleep(3)
        self.client=socket.create_connection(('127.0.0.1',self.port),timeout=12)
        self.stream=self.client.makefile('rb')
        assert self.recv()['applicationType']=='gecko'
        result=self.command('WebDriver:NewSession',{'acceptInsecureCerts':True})
        assert result['capabilities']['acceptInsecureCerts']
        print('Firefox',result['capabilities']['browserVersion'],'temporary profile')
        self.command('WebDriver:SetTimeouts',{'pageLoad':7500})

    def visit(self,url):
        self.command('WebDriver:Navigate',{'url':'about:blank'})
        try:
            self.command('WebDriver:Navigate',{'url':url})
            return self.command('WebDriver:GetTitle')['value']
        except ValueError as exc:
            return str(exc)

    def end(self):
        if not self.process:
            return
        try:
            if hasattr(self,'stream'):
                try:
                    self.command('Marionette:Quit',{'flags':['eForceQuit']})
                except (ValueError,EOFError,OSError):
                    pass
                self.stream.close()
                self.client.close()
            self.process.wait(timeout=7)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(5)
        self.process=None


class FirefoxTest(unittest.TestCase):
    server=Routes.server
    api=Routes.api

    def test_browser(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            profile=root/'profile'
            profile.mkdir()
            firefox=Firefox(profile,root)
            proxy=self.server(FakeChain)
            proxy.reject=proxy.leak=False
            proxy.denied=0
            proxy.ctx=tls_context(root)
            origin=self.server(lab.LocalOrigin)
            self.api_port=lab.free_port()
            self.mixed=lab.free_port()
            self.http='http://direct.invalid:'+str(origin.server_address[1])
            self.https='https://blocked.invalid:443'
            config=root/'config.yaml'
            config.write_text(f"""mode: rule
mixed-port: {self.mixed}
external-controller: 127.0.0.1:{self.api_port}
allow-lan: false
geo-auto-update: false
tun:
  enable: false
dns:
  enable: false
profile:
  store-selected: true
proxies:
- name: Front
  type: http
  server: 127.0.0.1
  port: {proxy.server_address[1]}
proxy-groups:
- name: Select
  type: select
  proxies:
  - Front
rules:
- DOMAIN,direct.invalid,DIRECT
- DOMAIN,blocked.invalid,REJECT
- MATCH,Select
""",encoding='utf8')
            process=subprocess.Popen([str(mihomo),'-d',str(root),'-f',str(config)],cwd=root,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                time.sleep(.8)
                self.assertIsNone(process.poll())
                with patch.object(control,'PREFIX',router.TAG):
                    def execute(cmd,port):
                        ctl=Engine(root,self.api,config)
                        return ctl.execute(cmd,port),ctl.state
                    asyncio.run(self.exercise(execute,firefox,proxy,origin))
            finally:
                firefox.end()
                process.terminate()
                process.wait(5)

    async def exercise(self,execute,firefox,proxy,origin):
        relay=Session(execute,self.api)
        monitor=asyncio.create_task(relay.monitor())
        rev=0
        async def send(action,**kw):
            nonlocal rev
            result=await relay.command(dict(action=action,rev=rev,**kw))
            rev=result['rev']
            return result
        async def visit(url,path,expected):
            title=await asyncio.to_thread(firefox.visit,url+'/'+path)
            self.assertEqual(title=='RH-RESIDENTIAL',expected,(path,title,relay.note,proxy.calls[-2:]))
            self.assertEqual(any(p==('/'+path).encode() for _,p in proxy.calls),expected,path)
            self.assertFalse(origin.calls, 'a request escaped the proxy')
            print(path,'via authenticated chain' if expected else 'blocked')
        try:
            await send('save',type='http',server='127.0.0.1',port='39002',username='local',password='fixture')
            await send('add',path=str(browser),policy='residential',directory=str(firefox.profile))
            await asyncio.to_thread(firefox.launch)
            with self.assertRaises(ProfileError):
                await send('remove',path=str(browser))
            print('live profile write refused')
            await visit(self.http,'initially-off',False)
            for mode in ('rule','global'):
                await send('mode',mode=mode)
                if mode=='rule':
                    await send('on')
                await visit(self.http,mode+'-http',True)
                await visit(self.https,mode+'-https',True)
            proxy.reject=True
            denied=proxy.denied
            await visit(self.http,'authentication-failure',False)
            self.assertGreater(proxy.denied,denied)
            proxy.reject=False
            await send('off')
            await visit(self.http,'switched-off',False)
            await visit(self.https,'https-off',False)
            await send('on')
            await visit(self.http,'recovered',True)
            self.assertFalse(proxy.leak)
            await relay.stop()
            await visit(self.http,'no-gateway',False)
            await send('read')
            await visit(self.https,'restart',True)
            self.assertIn('最近核验',(await send('read'))['firefoxStatus'])
            await send('off')
            await asyncio.to_thread(firefox.end)
            await send('remove',path=str(browser))
            self.assertEqual((firefox.profile/'user.js').read_bytes(),firefox.original)
            self.assertNotIn(b'127.0.0.1',(firefox.profile/'prefs.js').read_bytes())
            self.assertIn(b'user_pref("network.proxy.type", 0);',(firefox.profile/'prefs.js').read_bytes())
            print('user.js and original proxy preference restored')
        finally:
            monitor.cancel()
            await asyncio.gather(monitor,return_exceptions=True)
            await relay.stop()


if __name__=='__main__':
    browser=Path(sys.argv.pop()).resolve(strict=True)
    mihomo=Path(sys.argv.pop()).resolve(strict=True)
    if browser.name.lower()!='firefox.exe':
        raise SystemExit('Provide the local Firefox executable')
    # Do not discover the imported core test class here.
    unittest.main(defaultTest='FirefoxTest')
