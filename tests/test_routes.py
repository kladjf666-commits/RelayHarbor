"""Run with python3 -m unittest discover -s tests. Never opens a socket."""
import unittest
from copy import deepcopy
from unittest.mock import patch, AsyncMock, MagicMock
import control as c
import gateway as gw

class Routing(unittest.TestCase):
    def setUp(self):
        self.mode='rule'
        self.db={
            c.path(c.GROUP):{'all':['main',c.RELAY], 'now':'main'},
            c.path(c.GLOBAL):{'all':['DIRECT','node B','main',c.GROUP,c.RELAY], 'now':'node B'},
            c.path(c.FRONT):{'all':['main','node B','DIRECT'], 'now':'main'},
        }
        self.writes=[]
        self.fail=None
        mock=patch.object(c,'call',self.request)
        mock.start()
        self.addCleanup(mock.stop)

    def request(self,path,choice=None):
        if path=='/configs':
            return {'mode':self.mode, 'mixed-port':18080}
        data=self.db[path]
        if choice is None:
            return deepcopy(data)
        self.writes.append((path,choice))
        if self.fail==(path,choice): raise OSError('test failure')
        self.assertIn(choice,data['all'])
        data['now']=choice

    def test_cross_mode_restore(self):
        self.assertEqual(c.select('on'),'on')
        self.assertEqual(c.upstream(),18760)
        self.mode='global'
        self.assertEqual(c.select('read'),'global_on')
        self.assertEqual(c.upstream(),18763)
        self.assertEqual(c.group(c.FRONT)['now'],'node B')
        self.assertEqual(c.select('off'),'global_off')
        self.assertEqual(c.group(c.GLOBAL)['now'],'node B')
        self.mode='rule'
        self.assertEqual(c.select('read'),'off')
        with self.assertRaises(ValueError): c.upstream()

    def test_fresh_global(self):
        self.mode='global'
        self.db[c.path(c.GLOBAL)]['now']='DIRECT'
        self.assertEqual(c.select('on'),'global_on')
        self.assertEqual(c.upstream(),18760)
        self.mode='rule'
        self.assertEqual(c.select('off'),'off')
        self.assertEqual(c.group(c.GLOBAL)['now'],'DIRECT')

    def test_read_and_off_noop(self):
        for self.mode in ('rule','global','direct'):
            c.select('read')
            c.select('off')
        self.assertEqual(self.writes,[])
        self.assertEqual(c.mixed_port(),18080)

    def test_manual_change_wins(self):
        self.mode='global'
        c.select('on')
        self.db[c.path(c.GLOBAL)]['now']='main'
        self.assertEqual(c.select('read'),'global_off')
        c.select('off')
        self.assertEqual(c.group(c.GLOBAL)['now'],'main')

    def test_rollback(self):
        before=deepcopy(self.db)
        self.fail=(c.path(c.GLOBAL),c.GROUP)
        with self.assertRaises(OSError): c.select('on')
        self.assertEqual(self.db,before)

class Browser(unittest.IsolatedAsyncioTestCase):
    async def request(self,strict,error=None):
        r,w=AsyncMock(),MagicMock()
        r.readuntil.return_value=b'CONNECT example.com:443 HTTP/1.1\r\n\r\n'
        w.drain=AsyncMock()
        with patch.object(gw,'strict',return_value=strict), \
             patch.dict(gw.controller,{'mixed_port':lambda:19876}), \
             patch.object(gw,'local',new_callable=AsyncMock,side_effect=error,
                          return_value=(AsyncMock(),MagicMock())) as local, \
             patch.object(gw,'pump',new_callable=AsyncMock), \
             patch.object(gw,'raw_direct',new_callable=AsyncMock) as direct:
            direct.return_value=(AsyncMock(),MagicMock(),None)
            await gw.serve(r,w)
            local.assert_awaited_once_with(19876)
            return direct.await_count

    async def test_fallback_only_if_connection_refused(self):
        for strict in (True,False):
            self.assertEqual(await self.request(strict),0)
            self.assertEqual(await self.request(strict,TimeoutError()),0)
            self.assertEqual(await self.request(strict,ConnectionRefusedError()),int(not strict))
