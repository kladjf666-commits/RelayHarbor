"""No installed profiles, live controller, DNS providers, geodata or TUN."""
import asyncio
import os
from pathlib import Path
import socket
import socketserver
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import loopback as lab
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
import routing as router
import control
import guard
import json
from strict import StrictIngress
from engine import Engine
from relay import Session
from unittest.mock import patch


class Routes(unittest.TestCase):
    api = lab.LocalCore.api

    async def check_strict(self, root, entry, proxy):
        ctl=dict(call=self.api, RUNTIME=root, PREFIX=router.TAG)
        gate=StrictIngress(ctl)
        port=await gate.listen()
        async def connect():
            reader, writer=await asyncio.open_connection('127.0.0.1',port)
            writer.write(b'CONNECT blocked.invalid:443 HTTP/1.1\r\nHost: blocked.invalid\r\n\r\n')
            return reader,writer,await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'),4)
        try:
            _,w,header=await connect()
            self.assertIn(b'502',header)
            w.close()
            (root/'browser-route.json').write_text(json.dumps(entry),encoding='ascii')
            await gate.arm(entry)
            r,w,header=await connect()
            self.assertIn(b'200',header)
            self.assertEqual(proxy.calls[-2:],[(b'127.0.0.1:39002',False),(b'blocked.invalid:443',True)])
            gate.revoke()
            try:
                self.assertFalse(await asyncio.wait_for(r.read(1),1))
            except ConnectionResetError:
                pass
            w.close()
            _,w,header=await connect()
            self.assertIn(b'502',header)
            w.close()
        finally:
            await gate.close()

    def server(self, handler):
        test = socketserver.ThreadingTCPServer(('127.0.0.1',0), handler)
        test.calls = []
        threading.Thread(target=test.serve_forever,daemon=True).start()
        self.addCleanup(test.server_close)
        self.addCleanup(test.shutdown)
        return test

    def select(self,name):
        con=lab.http.client.HTTPConnection('127.0.0.1',self.api_port,timeout=4)
        try:
            con.request('PUT','/proxies/Select',json.dumps({'name':name}),{'Content-Type':'application/json'})
            self.assertEqual(con.getresponse().status,204)
        finally:
            con.close()

    def check_ordinary_app(self, proxy):
        # Different EXE. Feed only the isolated mixed port, never the system proxy.
        cmd=r'''
        $c=[Net.Sockets.TcpClient]::new("127.0.0.1",PORT)
        $s=$c.GetStream()
        $s.ReadTimeout=3000
        $data="CONNECT example.invalid:443 HTTP/1.1\nHost: example.invalid:443\n\nGET / HTTP/1.1\nHost: example.invalid\n\n"
        $b=[Text.Encoding]::ASCII.GetBytes($data.Replace('\n', [Environment]::NewLine))
        $s.Write($b,0,$b.Length)
        $r=[IO.StreamReader]::new($s)
        if($r.ReadToEnd() -notmatch '204 No Content'){exit 1}
        $c.Dispose()
        '''.replace('PORT',str(self.mixed))
        proxy.calls.clear()
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',cmd],
                       check=True,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(proxy.calls,[(b'example.invalid:443',False)])

    async def check_monitor(self,send,base):
        done=asyncio.Event()
        loop=asyncio.get_running_loop()
        def execute(cmd,port):
            reply=send(cmd['action'])
            if cmd['action']=='watch' and reply.get('locked'):
                loop.call_soon_threadsafe(done.set)
            return reply,{}
        session=Session(execute,self.api)
        self.assertTrue((await session.command({'action':'read'}))['synced'])
        task=asyncio.create_task(session.monitor())
        try:
            self.api('/configs?force=false',base)
            await asyncio.wait_for(done.wait(),5)
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'REJECT')
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            await session.stop()

    def test_windows(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.api_port = lab.free_port()
        # Hyper-V can reserve UDP ports that TCP bind(0) still selects.
        for _ in range(64):
            port = 49152 + secrets.randbelow(16384)
            if port == self.api_port:
                continue
            try:
                with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
                    for sock in (tcp, udp):
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                        sock.bind(('127.0.0.1', port))
                self.mixed = port
                break
            except OSError:
                continue
        else:
            self.fail('No loopback port available for TCP and UDP')
        proxy = self.server(lab.LocalProxy)
        origin = self.server(lab.LocalOrigin)
        port = origin.server_address[1]
        offline=socket.socket()
        self.addCleanup(offline.close)
        offline.bind(('127.0.0.1',0))
        config = root/'config.yaml'
        base = f"""mode: rule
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
- name: Down
  type: http
  server: 127.0.0.1
  port: {offline.getsockname()[1]}
proxy-groups:
- name: Select
  type: select
  proxies:
  - Front
  - Down
  - DIRECT
sub-rules:
  Basic:
  - DOMAIN,blocked.invalid,REJECT
  - DOMAIN,example.invalid,Select
  - DST-PORT,{port},DIRECT
  - MATCH,Select
rules:
- SUB-RULE,(NETWORK,TCP),Basic
- MATCH,Select
"""
        config.write_text(base,encoding='utf8')
        standby=guard.Standby(config)
        standby.file.parent.mkdir()
        original=b'function main(config) {\r\n  return config;\r\n}\r\n'
        standby.file.write_bytes(original)
        process = subprocess.Popen([str(core),'-d',str(root),'-f',str(config)],
            cwd=root, stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.terminate)
        time.sleep(.8)
        self.assertIsNone(process.poll())
        db = self.api('/proxies')['proxies']
        node = dict(type='http',server='127.0.0.1',port=39002,username='local',password='fixture',udp=False)
        for mode in ('global','rule'):
            for policy in ('original', 'residential', None):
                apps = [dict(path=sys.executable,policy=policy)] if policy else []
                candidate = router.compile_policy(base,db,node,mode,apps)
                self.api('/configs?force=false',candidate)
                proxy.calls.clear()
                with socket.create_connection(('127.0.0.1',self.mixed),timeout=3) as client:
                    client.sendall(b'CONNECT example.invalid:443 HTTP/1.1\r\nHost: example.invalid:443\r\n\r\n')
                    try:
                        lab.http.client.HTTPResponse(client).begin()
                        client.sendall(b'GET / HTTP/1.1\r\nHost: example.invalid\r\n\r\n')
                        response=lab.http.client.HTTPResponse(client)
                        response.begin()
                        self.assertEqual(response.status,204)
                    except (ConnectionError,lab.http.client.HTTPException):
                        if policy != 'residential':
                            raise
                expected = [(b'example.invalid:443',False)] if policy == 'original' else (
                    [] if policy else [(b'127.0.0.1:39002', False),(b'example.invalid:443',True)])
                self.assertEqual(proxy.calls,expected,(mode,policy,self.api('/rules')['rules'][:2]))
        self.api('/configs?force=false',base)
        self.assertEqual(config.read_text(encoding='utf8'),base)
        with patch.object(control,'PREFIX',router.TAG):
            entry=control.new_listener()
            payload=router.compile_policy(base,db,node,'rule',[],listener=entry)
            self.api('/configs?force=false',payload)
            asyncio.run(self.check_strict(root,entry,proxy))
            self.api('/configs?force=false',base)
            rev=0
            def send(name, **args):
                nonlocal rev
                result = Engine(root,self.api,config,standby).execute(dict(action=name,rev=rev,**args))
                rev=result['rev']
                return result
            send('save',type='http',server='127.0.0.1',port='39002',username='local',password='fixture')
            send('add',path=sys.executable,policy='original')
            self.assertTrue(send('on')['synced'])
            self.assertEqual(send('mode',mode='global')['active'],'global')
            self.assertEqual(send('remove',path=str(Path(sys.executable).resolve()))['apps'],[])
            self.assertEqual(send('off')['active'],'off')
            self.assertFalse(send('read')['enabled'])
            result=send('add',path=sys.executable,policy='residential')
            self.assertTrue(result['synced'])
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'REJECT')
            for mode in ('rule','global'):
                send('mode',mode=mode)
                if mode=='rule':
                    send('on')
                proxy.calls.clear()
                asyncio.run(self.check_process_policy(proxy))
                status=send('read')
                self.assertTrue(status['guarded'] and status['callbackReady'])
                self.select('Down')
                proxy.calls.clear()
                with socket.create_connection(('127.0.0.1',self.mixed),timeout=6) as sock:
                    sock.sendall(b'CONNECT 127.0.0.1:'+str(port).encode()+b' HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                    try:
                        sock.recv(1024)
                        sock.sendall(b'GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                        self.assertFalse(sock.recv(1024))
                    except ConnectionError:
                        pass
                self.assertEqual(origin.calls,[])
                self.assertEqual(proxy.calls,[])
                self.select('Front')
                asyncio.run(self.check_process_policy(proxy))
                self.api('/configs?force=false',config.read_text(encoding='utf8'))
                proxy.calls.clear()
                with socket.create_connection(('127.0.0.1',self.mixed),timeout=3) as sock:
                    sock.sendall(b'CONNECT example.invalid:443 HTTP/1.1\r\nHost: example.invalid:443\r\n\r\n')
                    try:
                        sock.recv(1024)
                        sock.sendall(b'GET / HTTP/1.1\r\nHost: example.invalid\r\n\r\n')
                        self.assertFalse(sock.recv(1024))
                    except ConnectionError:
                        pass
                self.assertEqual(proxy.calls,[])
                self.check_ordinary_app(proxy)
                blocked=send('watch')
                self.assertTrue(blocked['locked'],blocked['message'])
                self.assertFalse(blocked['synced'])
                self.check_ordinary_app(proxy)
                self.assertTrue(send('on')['synced'])
            self.select('DIRECT')
            self.assertTrue(send('watch')['locked'])
            self.select('Front')
            self.assertTrue(send('on')['synced'])
            with socket.create_connection(('127.0.0.1',self.mixed),timeout=3) as client:
                proxy.connected=threading.Event()
                client.sendall(b'CONNECT example.invalid:443 HTTP/1.1\r\nHost: example.invalid:443\r\n\r\n')
                self.assertIn(b'200',client.recv(1024))
                client.sendall(b'GET ')
                self.assertTrue(proxy.connected.wait(3))
                self.assertTrue(any((i['metadata'].get('processPath') or '').lower()==sys.executable.lower()
                                    for i in self.api('/connections')['connections']),self.api('/connections')['connections'])
                asyncio.run(self.check_monitor(send,base))
                try:
                    self.assertFalse(client.recv(1))
                except ConnectionError:
                    pass
            self.assertTrue(send('on')['synced'])
            send('off')
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'REJECT')
            send('remove',path=result['apps'][0]['path'])
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'Basic')
            self.assertEqual(config.read_text(encoding='utf8'),base)
            self.assertEqual(standby.file.read_bytes(),original)

    async def check_process_policy(self,proxy):
        # Original subscription rejects this target; the app override must win.
        reply=await lab.LocalCore.request(self,self.mixed,b'blocked.invalid:443')
        self.assertIn(b'204',reply)
        self.assertEqual(proxy.calls,[(b'127.0.0.1:39002',False),(b'blocked.invalid:443',True)])


if __name__ == '__main__':
    core=Path(sys.argv.pop()).resolve()
    unittest.main()
