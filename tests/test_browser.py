"""Local-only checks. No Clash controller, installed profiles or remote hosts."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from shared import browser_proxy as bp
from macos.legacy import gateway as gw, firefox_prefs as ff

TAG = '__relayharbor_exit_global_rule_0'
ENTRY = dict(port=27799,listen='127.0.0.1',type='http',proxy=TAG,name='RelayHarbor-'+'a'*16,users=[{'password':'fixture'}])


class Browser(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'browser-mode'
        self.managed(patch.object(gw,'MODE',self.path))
        self.managed(patch.dict(gw.controller,{'profile':self.fail,'mixed_port':self.fail,'call':self.fail}))

    def managed(self,mock):
        self.addCleanup(mock.stop)
        return mock.start()

    async def request(self,mode,error=None,change=None):
        self.path.write_text(mode)
        r,w=AsyncMock(),MagicMock()
        w.is_closing.return_value=False
        r.readuntil.return_value=b'CONNECT example.invalid:443 HTTP/1.1\r\n\r\n'
        w.drain=AsyncMock()
        async def connect(control,host,port):
            if change: self.path.write_text(change)
            if error: raise error
            return AsyncMock(),MagicMock()
        with patch.object(gw.proxy,'tunnel',side_effect=connect) as tunnel, \
             patch.object(gw.asyncio,'open_connection',side_effect=self.fail) as direct, \
             patch.object(gw,'pump',new_callable=AsyncMock):
            await gw.serve(r,w)
            return tunnel.await_count,direct.await_count,w.write.call_args[0][0].split()[1]

    async def test_off_and_old_values_do_not_enable_proxy(self):
        for value in ('off','strict','auto','','bad'):
            self.assertEqual(await self.request(value),(0,0,b'502'))

    async def test_running_browser_returns_to_clash_when_switched_off(self):
        received=[]
        async def local_clash(r,w):
            received.append(await r.readuntil(b'\r\n\r\n'))
            w.write(b'HTTP/1.1 200 OK\r\n\r\nvia-clash')
            await w.drain()
            w.close()
        clash=await asyncio.start_server(local_clash,'127.0.0.1',0)
        listener=await asyncio.start_server(gw.serve,'127.0.0.1',0)
        self.path.write_text('off')
        async with clash,listener:
            with patch.dict(gw.controller,{'mixed_port':lambda:clash.sockets[0].getsockname()[1],
                                           'profile':self.fail}):
                r,w=await asyncio.open_connection('127.0.0.1',listener.sockets[0].getsockname()[1])
                w.write(b'CONNECT example.invalid:443 HTTP/1.1\r\nProxy-Authorization: secret\r\n\r\n')
                await w.drain()
                self.assertEqual(await asyncio.wait_for(r.read(),3),b'HTTP/1.1 200 OK\r\n\r\nvia-clash')
                w.close()
                await w.wait_closed()
        self.assertEqual(received,[b'CONNECT example.invalid:443 HTTP/1.1\r\n\r\n'])

    async def test_no_direct_fallback_including_previous_auto(self):
        for mode in ('strict-clash','home-strict','home-auto'):
            self.assertEqual(await self.request(mode),(1,0,b'200'))
            for exc in (OSError(),asyncio.TimeoutError(),ValueError(),bp.Blocked()):
                self.assertEqual(await self.request(mode,exc),(1,0,b'502'))
            self.assertEqual(await self.request(mode,change='off'),(1,0,b'502'))

    def test_preflight_requires_pinned_residential_listener(self):
        path=self.path.parent/'browser-route.json'
        values={'/configs':{'mode':'rule','mixed-port':7897},
                '/proxies/'+TAG:{'name':TAG,'type':'Http','dialer-proxy':'front'}}
        ctl={'call':values.__getitem__,'PREFIX':'__relayharbor_exit_','RUNTIME':self.path.parent}
        ctl['preference']=lambda:'rule'
        with self.assertRaises(bp.Blocked): bp.route(ctl)
        ctl['preference']=lambda:'global'
        values['/rules']={'rules':[dict(type='Network',payload='tcp',proxy=TAG),
                                    dict(type='Match',proxy='REJECT')]}
        self.assertEqual(bp.route(ctl),dict(port=7897,proxy=TAG))
        values['/rules']['rules'][0]['proxy']='DIRECT'
        with self.assertRaises(bp.Blocked): bp.route(ctl)
        path.write_text(json.dumps(ENTRY))
        self.assertEqual(bp.route(ctl),ENTRY)
        for mode in ('global','direct'):
            values['/configs']['mode']=mode
            with self.assertRaises(bp.Blocked): bp.route(ctl)
        values['/configs']['mode']='rule'
        for bad in (dict(ENTRY,port=7897),dict(ENTRY,proxy='DIRECT'),dict(ENTRY,listen='0.0.0.0')):
            path.write_text(json.dumps(bad))
            with self.assertRaises(bp.Blocked): bp.route(ctl)

    def test_match_exact_outbound_and_connection(self):
        meta=dict(sourceIP='127.0.0.1',sourcePort='10000',network='tcp',
                  host='example.invalid',destinationPort='443',inboundName=ENTRY['name'],inboundPort='27799',specialProxy=TAG)
        item=dict(metadata=meta,chains=[TAG],rule='Network')
        args=(10000,'example.invalid',443,ENTRY)
        self.assertTrue(bp.verified([item],*args))
        self.assertFalse(bp.verified([dict(item,metadata=dict(meta,sourcePort='1234'))],*args))
        for bad in [dict(item,chains=['DIRECT']),dict(item,chains=['A']),dict(item,chains=[]),
                    dict(item,metadata=dict(meta,host='other.invalid')),dict(item,metadata=dict(meta,inboundName='mixed'))]:
            with self.assertRaises(bp.Blocked): bp.verified([bad],*args)

    async def test_switch_closes_old_streams_only(self):
        old,new=MagicMock(),MagicMock()
        with patch.object(gw,'browser_streams',{old:'off',new:'strict-clash'}):
            self.path.write_text('strict-clash')
            watcher=asyncio.create_task(gw.watch_mode())
            try:
                await asyncio.sleep(.16)
                old.transport.abort.assert_called_once()
                new.transport.abort.assert_not_called()
                self.path.write_text('off')
                await asyncio.sleep(.15)
                new.transport.abort.assert_called()
            finally:
                watcher.cancel()
                await asyncio.gather(watcher,return_exceptions=True)

    async def test_failed_old_check_spares_new_connections(self):
        self.path.write_text('strict-clash')
        old,new=MagicMock(),MagicMock()
        async def failed(*args):
            gw.protected_routes[new]=gw.generation()
            raise TimeoutError()
        with patch.object(gw,'protected_routes',{old:None}), \
             patch.object(asyncio,'to_thread',failed), \
             patch.object(asyncio,'sleep',side_effect=[None,asyncio.CancelledError]):
            with self.assertRaises(asyncio.CancelledError):
                await gw.guard_route()
            old.transport.abort.assert_called_once()
            new.transport.abort.assert_not_called()

    async def test_route_rotation_and_fast_round_trip(self):
        self.path.write_text('strict-clash')
        route=self.path.parent/'browser-route.json'
        route.write_text('old')
        old,quick,new=MagicMock(),MagicMock(),MagicMock()
        initial=gw.generation()
        policy=gw.generation(self.path)
        route.write_text('replacement')
        self.path.write_text('off')
        temp=self.path.with_suffix('.new')
        temp.write_text('strict-clash')
        temp.replace(self.path)
        with patch.object(gw,'browser_streams',dict.fromkeys((old,quick,new),'strict-clash')), \
             patch.object(gw,'protected_routes',{old:initial,new:gw.generation()}), \
             patch.object(gw,'policy_versions',{quick:policy,new:gw.generation(self.path)}), \
             patch.object(asyncio,'sleep',side_effect=[None,asyncio.CancelledError]):
            with self.assertRaises(asyncio.CancelledError):
                await gw.watch_mode()
            old.transport.abort.assert_called_once()
            quick.transport.abort.assert_called_once()
            new.transport.abort.assert_not_called()

    async def test_blocked_route_never_receives_browser_payload(self):
        for reason in ('mismatch','timeout','407','rotation'):
            with self.subTest(reason=reason):
                await self.blocked_payload(reason)

    async def blocked_payload(self,reason):
        sent=[]
        async def fake_mixed(r,w):
            sent.append(await r.readuntil(b'\r\n\r\n'))
            w.write(b'HTTP/1.1 407 Denied\r\n\r\n' if reason=='407' else b'HTTP/1.1 200 OK\r\n\r\n')
            await w.drain()
            sent.append(await r.read())
            w.close()
        self.path.write_text('strict-clash')
        async with await asyncio.start_server(fake_mixed,'127.0.0.1',0) as server:
            entry=dict(ENTRY,port=server.sockets[0].getsockname()[1])
            def connections(path):
                if reason=='timeout': raise TimeoutError()
                return {'connections':[]}
            with patch.object(bp,'route',side_effect=[entry,dict(entry,port=1)]), \
                 patch.object(bp,'verified',return_value=True,side_effect=bp.Blocked if reason=='mismatch' else None),patch.object(gw.proxy,'tunnel',bp.tunnel), \
                 patch.dict(gw.controller,{'call':connections}):
                async with await asyncio.start_server(gw.serve,'127.0.0.1',0) as listener:
                    r,w=await asyncio.open_connection('127.0.0.1',listener.sockets[0].getsockname()[1])
                    w.write(b'GET http://example.invalid/page HTTP/1.1\r\nCookie: secret\r\n\r\n')
                    await w.drain()
                    self.assertIn(b'502',await asyncio.wait_for(r.read(),3))
                    w.close()
                    await w.wait_closed()
        self.assertTrue(sent[0].startswith(b'CONNECT example.invalid:80 HTTP/1.1'))
        self.assertNotIn(b'Cookie',sent[0])
        self.assertEqual(sent[1],b'')

class Firefox(unittest.TestCase):
    def test_direct_switches_and_restores_original(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ff, 'TRACK', Path(tmp)/'track.json'):
            p, u = Path(tmp)/'prefs.js', Path(tmp)/'user.js'
            user = 'user_pref("unrelated", 2);\n'
            orig = {'network.proxy.type':5, 'network.proxy.http':'previous.test',
                    'network.proxy.http_port':8000, 'network.trr.mode':2}
            p.write_text(user + ff.render(orig))
            u.write_text(user)
            ff.configure(tmp, True)
            p.write_text(user + ff.render(ff.PREFS))
            ff.configure(tmp, True, direct=True)
            ff.configure(tmp, True, direct=True)
            self.assertEqual(ff.values(u.read_text()), {'network.proxy.type':0, 'network.trr.mode':5})
            self.assertNotIn('18758', u.read_text())
            self.assertEqual(ff.values(p.read_text()), orig)
            self.assertEqual(u.read_text().count(ff.BEGIN), 1)
            p.write_text(user + ff.render(dict(orig, **{'network.proxy.type':0, 'network.trr.mode':5})))
            ff.configure(tmp, True)
            self.assertEqual(ff.values(u.read_text()), ff.PREFS)
            # Restore before Firefox even started in the new mode.
            ff.configure(tmp, False)
            self.assertEqual(ff.values(p.read_text()), orig)
            self.assertEqual(u.read_text(), user)
            self.assertEqual(json.loads(ff.TRACK.read_text()), {})

    def test_upgrade_direct_without_losing_original_dns(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ff, 'TRACK', Path(tmp)/'track.json'):
            p, u = Path(tmp)/'prefs.js', Path(tmp)/'user.js'
            key = str(Path(tmp).resolve())
            original = {'network.proxy.type':5, 'network.trr.mode':3}
            ff.TRACK.write_text(json.dumps({key:original}))
            legacy = ff.render({'network.proxy.type':0})
            u.write_text(ff.BEGIN+'\n'+legacy+ff.END+'\n')
            p.write_text(legacy+ff.render({'network.trr.mode':3}))
            for direct in (True, False, True, True):
                ff.configure(tmp, True, direct=direct)
                current = ff.values(u.read_text())
                self.assertEqual(current['network.trr.mode'], 5)
                self.assertEqual(current['network.proxy.type'], 0 if direct else 1)
                self.assertEqual(u.read_text().count(ff.BEGIN), 1)
                self.assertEqual(json.loads(ff.TRACK.read_text())[key], original)
                p.write_text(ff.render(current))
            ff.configure(tmp, False)
            self.assertEqual(ff.values(p.read_text()), original)
            self.assertNotIn(ff.BEGIN, u.read_text())

    def test_direct_restores_absent_dns_preference(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ff, 'TRACK', Path(tmp)/'track.json'):
            p, u = Path(tmp)/'prefs.js', Path(tmp)/'user.js'
            custom = 'user_pref("network.trr.uri", "https://example.invalid/dns-query");\n'
            p.write_text(custom)
            ff.configure(tmp, True, direct=True)
            self.assertEqual(ff.values(u.read_text()), {'network.proxy.type':0, 'network.trr.mode':5})
            p.write_text(custom + ff.render(ff.values(u.read_text())))
            ff.configure(tmp, False)
            self.assertEqual(p.read_text(), custom)

    def test_direct_only_does_not_override_unrelated_user_edits(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ff, 'TRACK', Path(tmp)/'track.json'):
            p, u = Path(tmp)/'prefs.js', Path(tmp)/'user.js'
            p.write_text('user_pref("network.proxy.type", 1);\n')
            ff.configure(tmp, True, direct=True)
            p.write_text(ff.render({'network.proxy.type':0,'network.trr.mode':3}))
            ff.configure(tmp, False)
            self.assertEqual(ff.values(p.read_text()), {'network.proxy.type':1,'network.trr.mode':3})
            self.assertNotIn(ff.BEGIN, u.read_text())

    def test_managed_restore_preserves_custom_settings(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ff,'TRACK',Path(tmp)/'track.json'):
            p=Path(tmp)/'prefs.js'
            u=Path(tmp)/'user.js'
            user='user_pref("unrelated", 2);\n'
            u.write_text(user)
            p.write_text(user+'user_pref("network.proxy.type", 5);\n')
            ff.configure(tmp,False)
            self.assertFalse(ff.TRACK.exists())
            ff.configure(tmp,True)
            ff.configure(tmp,True)
            self.assertEqual(u.read_text().count(ff.BEGIN),1)
            self.assertIn('18758',u.read_text())
            p.write_text(user+ff.render(ff.PREFS))
            ff.configure(tmp,False)
            self.assertEqual(u.read_text(),user)
            self.assertEqual(p.read_text(),user+'user_pref("network.proxy.type", 5);\n')
            self.assertEqual(json.loads(ff.TRACK.read_text()),{})

    def test_damaged_markers_never_overwrite_preferences(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ff,'TRACK',Path(tmp)/'track.json'):
            p,u=Path(tmp)/'prefs.js',Path(tmp)/'user.js'
            p.write_text(ff.render(ff.PREFS))
            for text in (ff.BEGIN,ff.END,ff.END+'\n'+ff.BEGIN,(ff.BEGIN+ff.END)*2):
                u.write_text(text)
                for enabled in (True,False):
                    with self.assertRaises(ValueError):
                        ff.configure(tmp,enabled)
                    self.assertEqual(u.read_text(),text)
                    self.assertEqual(p.read_text(),ff.render(ff.PREFS))
                    self.assertFalse(ff.TRACK.exists())

    def test_old_profile(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ff,'TRACK',Path(tmp)/'track.json'):
            p=Path(tmp)/'prefs.js'
            u=Path(tmp)/'user.js'
            old=ff.render({'network.proxy.type':1,'network.proxy.ssl_port':18758})
            u.write_text(ff.BEGIN+'\n'+old+ff.END+'\n')
            p.write_text(old+'user_pref("network.trr.mode", 2);\n')
            ff.configure(tmp,False)
            self.assertEqual(p.read_text(),'user_pref("network.trr.mode", 2);\n')
            self.assertEqual(u.read_text(),'')
