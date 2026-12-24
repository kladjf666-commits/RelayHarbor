"""Local-only Windows regression suite. No installed controllers or profiles."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'windows'))
import engine
import control
import routing
import firefox_binding as fx
from strict import StrictIngress
from test_routes import FIXTURE, EXIT


class Policy(unittest.TestCase):
    def test_callback_is_exact_and_pinned_only_while_enabled(self):
        base=FIXTURE+"hosts:\n  'custom.invalid': 192.0.2.1\nmixed-port: 7897\nexternal-controller: 127.0.0.1:9090\n"
        pinned=routing.pin_localhost(base)
        self.assertEqual(routing.pin_localhost(pinned),pinned)
        self.assertIn("'custom.invalid': 192.0.2.1",pinned)
        self.assertIn('localhost: 127.0.0.1',pinned)
        with self.assertRaises(ValueError):
            routing.pin_localhost(FIXTURE+"hosts:\n  localhost: 192.0.2.1\n")
        allow,stop=routing.callback_rules(base,dict(port=17777))
        self.assertIn('(DOMAIN,localhost)',allow)
        self.assertIn('(IP-CIDR,127.0.0.1/32,no-resolve)',allow)
        self.assertIn('(NETWORK,TCP)',allow)
        for port in [7897,9090,17777]:
            self.assertIn(f'NOT,((DST-PORT,{port}))',allow)
        self.assertEqual(stop,'DOMAIN,localhost,REJECT')
        self.assertEqual(routing.compile_policy(base,{},None,'off',[]),base)

    def test_forward_http_headers(self):
        host,port,header=StrictIngress.parse(
            b'GET http://direct.invalid:8080/a?x=1 HTTP/1.1\r\nHost: wrong.invalid\r\n'
            b'Proxy-Authorization: secret\r\nProxy-Connection: keep-alive\r\nAccept: text/plain\r\n\r\n')
        self.assertEqual((host,port),('direct.invalid',8080))
        self.assertEqual(header,b'GET /a?x=1 HTTP/1.1\r\nHost: direct.invalid:8080\r\n'
                                b'Accept: text/plain\r\nConnection: close\r\n\r\n')
        for target in (b'127.0.0.1:443', b'[::1]:80', b'192.168.0.1:80', b'localhost:80'):
            with self.assertRaises(ValueError):
                StrictIngress.parse(b'CONNECT '+target+b' HTTP/1.1\r\n\r\n')

    def test_direct_networks(self):
        rows=list(routing.local_rules(['192.168.4.18/255.255.255.0','0.0.0.0/0','8.8.8.8/32','fdac::1/64']))
        self.assertIn('IP-CIDR,192.168.4.0/24,DIRECT,no-resolve',rows)
        self.assertIn('IP-CIDR6,fdac::/64,DIRECT,no-resolve',rows)
        self.assertEqual(len(rows),4)

    def test_paths(self):
        for path in ['test.exe',r'C:\demo,a.exe',r'C:\fake.exe,GLOBAL',r'C:\fake*.exe',r'C:\fake.log',
                     r'\\share\data\x.exe',r'C:\x).exe']:
            with self.assertRaises(ValueError):
                routing.normalize(path)
        self.assertTrue(routing.normalize(r'C:\Program Files (x86)\示例\demo.exe'))
        for path in [r'C:\codex.exe',r'C:\RelayHarbor.exe',r'C:\verge-mihomo.exe',
                     r'C:\WindowsApps\OpenAI.Codex_1.0\app\ChatGPT.exe']:
            self.assertEqual(routing.normalize(path),path)

    def test_block_before_default(self):
        apps=[dict(path=r'C:\Edge\msedge.exe',policy='residential')]
        result=routing.compile_policy(FIXTURE,{},None,'off',apps)
        self.assertEqual(control.rule_list(control.body(result,'rules'))[0],
                         r'PROCESS-PATH,C:\Edge\msedge.exe,REJECT')
        apps[0]['policy']='original'
        self.assertEqual(routing.compile_policy(FIXTURE,{},None,'off',apps),FIXTURE)
        apps[0]['policy']='default'
        with self.assertRaises(ValueError):
            routing.compile_policy(FIXTURE,{},None,'off',apps)

    def test_separate_subscription_branch(self):
        db={'GLOBAL':{'all':['订阅'],'type':'Selector'}, '节点 1X':{'type':'Http'},
            '订阅':{'all':['节点 1X'],'now':'节点 1X','type':'Selector'},'视频':{'all':['订阅'],'type':'Selector'}}
        with patch.object(control,'PREFIX',routing.TAG):
            for mode in ['global','rule']:
                text=routing.compile_policy(FIXTURE,db,EXIT,mode,[dict(path=r'C:\A.exe',policy='original')])
                original=control.body(text,'sub-rules')
                self.assertNotIn(routing.TAG,original)
                self.assertIn('DOMAIN,blocked.invalid,REJECT',original)
                self.assertIn('DOMAIN-SUFFIX,media.invalid,视频',original)
                self.assertIn('MATCH,订阅',original)

    def test_front_must_not_be_direct_or_a_cycle(self):
        for dest in ('DIRECT','REJECT','A',None):
            with self.assertRaises(ValueError):
                routing.check_front('A',{'A':{'type':'Selector','all':[dest],'now':dest}})

    def test_endpoint(self):
        for data in [dict(type='http',server='https://host',port='80'),
                     dict(type='http',server='localhost',port='70000'),
                     dict(type='socks5',server='host',port='100',username='no_password')]:
            with self.assertRaises(engine.Problem):
                engine.endpoint(data)


@unittest.skipUnless(sys.platform=='win32','Uses Windows DPAPI')
class Store(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.rev=0
        self.config=self.root/'test.yaml'
        self.config.write_text(FIXTURE,encoding='utf8')
        self.secret=dict(server='sample.invalid',type='http',port='3128',username='local',password='secret-canary')

    def request(self,action,**args):
        ctl=engine.Engine(self.root,lambda *_:None,self.config)
        reply=ctl.execute(dict(action=action,rev=self.rev,**args))
        self.rev=reply['rev']
        return reply

    def test_password(self):
        reply=self.request('save',**self.secret)
        self.assertTrue(reply['profile']['hasPassword'])
        self.assertNotIn('secret-canary',str(reply))
        self.assertNotIn(b'secret-canary',(self.root/'state.bin').read_bytes())
        self.secret['password']=''
        self.assertTrue(self.request('save',**self.secret)['profile']['hasPassword'])
        self.secret['server']='changed.invalid'
        with self.assertRaises(engine.Problem):
            self.request('save',**self.secret)

    def test_bind_remove_and_no_process_rule_without_controller(self):
        self.assertEqual(self.request('read')['apps'],[])
        with self.assertRaises(engine.Problem):
            self.request('add',path=sys.executable,policy='residential')
        app=self.request('add',path=sys.executable,policy='original')['apps'][0]
        with self.assertRaises(engine.Problem):
            self.request('add',path=sys.executable,policy='original')
        self.request('remove',path=app['path'])
        self.assertEqual(self.request('read')['apps'],[])

    def test_profile_write_rollback(self):
        user=self.root/'user.js'
        user.write_bytes(b'// user preference with no newline')
        prefs=self.root/'prefs.js'
        prefs.write_bytes(b'user_pref("network.proxy.type", 5);\n')
        record=dict(directory=str(self.root),port=39889)
        with self.assertRaisesRegex(RuntimeError,'cancelled'):
            with fx.change(record,True):
                self.assertTrue(fx.matches(record))
                raise RuntimeError('cancelled')
        self.assertEqual(user.read_bytes(),b'// user preference with no newline')
        with fx.change(record,True):
            pass
        prefs.write_bytes(b'user_pref("network.proxy.type", 1);\nuser_pref("network.proxy.http_port", 4321);\n')
        with fx.change(record,False):
            pass
        self.assertEqual(user.read_bytes(),b'// user preference with no newline')
        self.assertIn(b'"network.proxy.type", 5',prefs.read_bytes())
        self.assertIn(b'"network.proxy.http_port", 4321',prefs.read_bytes())

    def test_profile_unexpected_change_is_not_overwritten(self):
        user=self.root/'user.js'
        (self.root/'prefs.js').touch()
        record=dict(directory=str(self.root),port=39889)
        with fx.change(record,True):
            pass
        user.write_bytes(user.read_bytes().replace(b'39889',b'8000'))
        self.assertFalse(fx.matches(record))
        with self.assertRaises(fx.ProfileError):
            with fx.change(record,False):
                self.fail()
        self.assertIn(b'8000',user.read_bytes())

    def test_invalid_data_not_replaced(self):
        (self.root/'state.bin').write_bytes(b'corrupt')
        with self.assertRaises(engine.Problem):
            self.request('save',**self.secret)
        self.assertEqual((self.root/'state.bin').read_bytes(),b'corrupt')

    def test_revision_and_missing_clash(self):
        self.request('save',**self.secret)
        with self.assertRaises(engine.Problem):
            self.request('on')
        self.rev=0
        with self.assertRaises(engine.Problem):
            self.request('mode',mode='global')

    def test_partial_write_requires_reconciliation(self):
        self.request('save',**self.secret)
        (self.root/'applying').touch()
        self.assertTrue(self.request('read')['pending'])
        with self.assertRaises(engine.Problem):
            self.request('mode',mode='global')
