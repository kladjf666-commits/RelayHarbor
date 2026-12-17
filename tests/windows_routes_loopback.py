"""No installed profiles, live controller, DNS providers, geodata or TUN."""
import asyncio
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

import loopback as lab
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
import routing as router
import control
import json
from strict import StrictIngress
from engine import Engine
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

    def test_windows(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.api_port = lab.free_port()
        self.mixed = lab.free_port()
        proxy = self.server(lab.LocalProxy)
        origin = self.server(lab.LocalOrigin)
        port = origin.server_address[1]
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
proxy-groups:
- name: Select
  type: select
  proxies:
  - Front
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
                result = Engine(root,self.api,config).execute(dict(action=name,rev=rev,**args))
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
            send('off')
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'REJECT')
            send('remove',path=result['apps'][0]['path'])
            self.assertEqual(self.api('/rules')['rules'][0]['proxy'],'Basic')
            self.assertEqual(config.read_text(encoding='utf8'),base)

    async def check_process_policy(self,proxy):
        # Original subscription rejects this target; the app override must win.
        reply=await lab.LocalCore.request(self,self.mixed,b'blocked.invalid:443')
        self.assertIn(b'204',reply)
        self.assertEqual(proxy.calls,[(b'127.0.0.1:39002',False),(b'blocked.invalid:443',True)])


if __name__ == '__main__':
    core=Path(sys.argv.pop()).resolve()
    unittest.main()
