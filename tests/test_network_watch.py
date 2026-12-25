"""Offline health and IP checks. No network, user registry, or system proxy."""
import threading
from unittest.mock import patch
import test_t09 as base
import network_watch as watch
import core_api


class WatchTests(base.T09Fixture):
    def connect(self, *, home=False, backup=False, extra=False, mode='rule'):
        doc = base.fixture_doc()
        if extra:
            doc = base.fixture_doc(group_members=['A','B','C'], proxies_extra=
                '- {name: C, type: http, server: 127.0.0.1, port: 39004}')
        s = self.prepared(doc)
        if backup:
            first = s.active_id
            other = self.dir / 'backup.yaml'
            other.write_text(doc.replace('name: B,','name: Tokyo,').replace('B]','Tokyo]'), encoding='utf8')
            self.other = s.import_local(other)['activeId']
            self.assertFalse(s.switch_subscription(first)['error'])
        self.assertFalse(s.select('手动组','A')['error'])
        self.assertFalse(s.set_mode(mode)['error'])
        if home:
            self.assertFalse(s.save_residential(self.profile())['error'])
            self.assertFalse(s.set_residential(True,'global')['error'])
        self.assertTrue(s.connect(0)['connected'])
        self.assertEqual(watch.current(s)[0], 'A')
        return s

    def monitor(self, s, delays, subs=False):
        self.calls = []
        def delay(api, node, url, timeout):
            self.calls.append((node,url))
            if (node,url) in delays:
                return delays[(node,url)]
            if node not in delays:
                raise core_api.ControllerTimeout('timeout')
            return delays[node]
        mock = patch.object(base.t06.T06API,'delay',delay)
        mock.start()
        self.addCleanup(mock.stop)
        s.handle(dict(action='read',watch=dict(nodes=True,subscriptions=subs)))

    def scan(self, s):
        w = s._watch
        w.next_check = 0
        old = w.worker
        s.handle(dict(action='read'))
        self.assertIsNot(old,w.worker,w.view())
        w.worker.join(5)
        self.assertFalse(w.worker.is_alive())
        self.assertNotIn('未完成',w.message)

    def failure(self, s):
        self.scan(s)
        self.assertEqual(s._watch.failures,1)
        self.assertIsNone(s._watch.pending)
        self.scan(s)

    def test_disabled_and_subs_alone(self):
        s = self.connect()
        s.handle(dict(action='read',watch={'subscriptions':True}))
        s._watch.next_check = 0
        s.handle(dict(action='read'))
        self.assertIsNone(s._watch.worker)

    def test_fallback_endpoint(self):
        s = self.connect()
        self.monitor(s,{('A',watch.TEST_URLS[1]):48})
        self.scan(s)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(s._watch.failures,0)

    def test_fastest_in_same_group(self):
        s = self.connect(extra=True)
        self.monitor(s,{'B':75,'C':37})
        self.failure(s)
        result = s.handle(dict(action='read'))
        self.assertFalse(result['error'])
        self.assertEqual(watch.current(s)[0],'C',result['watch'])
        self.assertIn('已自动切换',result['notice'])

    def test_cancel_pending(self):
        s = self.connect()
        self.monitor(s,{'B':45})
        self.failure(s)
        self.assertIsNotNone(s._watch.pending)
        s.handle(dict(action='read',watch={}))
        self.assertEqual(watch.current(s)[0],'A')
        self.assertIsNone(s._watch.pending)

    def test_cross_subscription_home(self):
        s = self.connect(home=True,backup=True)
        self.monitor(s,{'Tokyo':39},True)
        self.failure(s)
        self.assertIn(('Tokyo',watch.TEST_URLS[0]),self.calls)
        self.assertGreaterEqual(self.calls.count(('B',watch.TEST_URLS[1])),2)
        result = s.handle(dict(action='read'))
        self.assertEqual(s.active_id,self.other,(result['watch'],result['error']))
        self.assertTrue(s._residential_active)
        self.assertEqual(watch.current(s)[0],'Tokyo')

    def test_global(self):
        s = self.connect(mode='global')
        self.monitor(s,{'B':82})
        self.failure(s)
        result = s.handle(dict(action='read'))
        self.assertEqual(watch.current(s)[0],'B',result['watch'])

    def test_no_healthy_backup(self):
        s = self.connect(home=True,backup=True)
        first = s.active_id
        self.monitor(s,{},True)
        self.failure(s)
        self.assertIsNone(s._watch.pending)
        self.assertIsNone(s._watch.temp)
        s.handle(dict(action='read'))
        self.assertTrue(s._residential_active)
        self.assertEqual(s.active_id,first)

    def test_subs_disabled(self):
        s = self.connect(backup=True)
        self.monitor(s,{'Tokyo':50})
        self.failure(s)
        self.assertFalse(any(n=='Tokyo' for n,_ in self.calls))
        self.assertIsNone(s._watch.pending)

    def test_ip_both_sides(self):
        s = self.prepared()
        s.select('手动组','A')
        calls = []
        def baseline(sealed):
            calls.append('before')
            return dict(status='ok',address='192.0.2.1')
        def probe(*args,**kwargs):
            calls.append(watch.current(s)[0])
            return dict(status='ok',address='192.0.2.'+str(len(calls)))
        def start(key,route,*args,**kwargs):
            s._dashboard.snapshot(route)
            s._dashboard.results[key]=probe()
        with patch.object(watch,'baseline',baseline), patch.object(watch.dashboard_probe,'probe',probe), \
                patch.object(s._dashboard,'start',start):
            s.handle(dict(action='connect',port=0,watch={'ip':True}))
            result=s.handle(dict(action='select',group='手动组',node='B'))
            self.assertEqual(calls,['before','A','A','B'])
            self.assertEqual(result['watch']['origin']['address'],'192.0.2.1')
            self.assertEqual(result['watch']['previous']['address'],'192.0.2.3')
            self.assertEqual(result['dashboard']['ip']['address'],'192.0.2.4')
            s.handle(dict(action='read'))
            result=s.handle(dict(action='select',group='手动组',node='A',watch={}))
            self.assertIsNone(result['watch']['origin'])
            self.assertEqual(len(calls),4)


    def test_connect_returns_while_opening_ip_pending(self):
        s = self.prepared()
        release = threading.Event()
        def slow(sealed):
            release.wait(5)
            return dict(status='ok', address='192.0.2.1')
        with patch.object(watch, 'baseline', slow), patch.object(s._dashboard, 'start'):
            try:
                result = s.handle(dict(action='connect',port=0,watch={'ip':True}))
                task = s._watch.opening
                self.assertTrue(result['connected'], result['error'])
                self.assertEqual(result['watch']['origin']['status'], 'pending')
                self.assertTrue(task.sealed.is_set())
                self.assertFalse(task.done.is_set())
            finally:
                release.set()
            self.assertTrue(task.done.wait(2))
            after = s.handle(dict(action='read'))
            self.assertEqual(after['watch']['origin']['address'], '192.0.2.1')
            self.assertEqual(after['watch']['origin'], after['watch']['previous'])
            self.assertEqual(result['watch']['origin']['status'], 'pending')

    def test_opening_probe_never_replaces_newer_route(self):
        s = self.prepared()
        s.select('手动组','A')
        release = threading.Event()
        def slow(sealed):
            release.wait(5)
            return dict(status='ok', address='192.0.2.1')
        with patch.object(watch, 'baseline', slow), patch.object(s._dashboard, 'start'), \
                patch.object(watch.dashboard_probe, 'probe', return_value=dict(status='ok', address='192.0.2.2')):
            try:
                s.handle(dict(action='connect',port=0,watch={'ip':True}))
                task = s._watch.opening
                s.handle(dict(action='select',group='手动组',node='B'))
            finally:
                release.set()
            self.assertTrue(task.done.wait(2))
            after = s.handle(dict(action='read'))
            self.assertEqual(after['watch']['origin']['address'], '192.0.2.1')
            self.assertEqual(after['watch']['previous']['address'], '192.0.2.2')

    def test_disconnect_or_disable_drops_opening_result(self):
        for command in (dict(action='disconnect'),dict(action='read', watch={'ip':False})):
            s = self.prepared()
            release = threading.Event()
            def slow(sealed):
                release.wait(5)
                return dict(status='ok', address='192.0.2.1')
            with patch.object(watch, 'baseline', slow), patch.object(s._dashboard, 'start'):
                try:
                    s.handle(dict(action='connect',port=0,watch={'ip':True}))
                    task = s._watch.opening
                    s.handle(command)
                    self.assertIsNone(s._watch.opening)
                finally:
                    release.set()
                self.assertTrue(task.done.wait(2))
                self.assertIsNone(s.handle(dict(action='read'))['watch']['origin'])
                s.close()

    def test_late_tls_handshake_sends_no_baseline_request(self):
        sealed = threading.Event()
        with patch.object(watch.https_trust, 'client_context'), \
                patch.object(watch.http.client,'HTTPSConnection') as factory:
            conn = factory.return_value
            conn.connect.side_effect = sealed.set
            with self.assertRaises(TimeoutError):
                watch.baseline(sealed)
            self.assertFalse(conn.auto_open)
            conn.request.assert_not_called()
            conn.close.assert_called_once()

    def test_loopback_backup_core(self):
        """Real Mihomo nodes, local 204 target, no upstream traffic."""
        if base.os.name != 'nt' or not base.CANDIDATE.is_file():
            self.skipTest('Windows local candidate required')
        import socketserver
        class Dead(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(1024)
        dead = base.t05.StaticServer(Dead)
        target = base.t05.StaticServer(base.t05.TargetHandler)
        good = base.t05.StaticServer(base.t06.T06ForwardHandler, marker='Tokyo')
        good.target_port = target.server_address[1]
        good.echo_port = 0
        for server in (dead,target,good):
            base.t05.start_server(server)
            self.addCleanup(server.close)
        doc = base.fixture_doc().replace('39002',str(dead.server_address[1])).replace(
            '39003',str(dead.server_address[1]))
        self.yaml.write_text(doc,encoding='utf8')
        backup = self.dir/'backup.yaml'
        backup.write_text(doc.replace('name: B,','name: Tokyo,').replace('B]','Tokyo]').replace(
            'name: Tokyo, type: http, server: 127.0.0.1, port: '+str(dead.server_address[1]),
            'name: Tokyo, type: http, server: 127.0.0.1, port: '+str(good.server_address[1])),encoding='utf8')
        s = base.standalone.StandaloneSession(base.CANDIDATE,base.CANDIDATE_SHA256,
            base.CANDIDATE_VERSION,data_root=self.data,fetcher=base.t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        first = s.import_local(self.yaml)['activeId']
        second = s.import_local(backup)['activeId']
        self.assertFalse(s.switch_subscription(first)['error'])
        self.assertFalse(s.select('手动组','A')['error'])
        self.assertTrue(s.connect(0)['connected'])
        url = 'http://127.0.0.1:%d/delay'%good.target_port
        with patch.object(watch,'TEST_URLS',(url,url)):
            s.handle(dict(action='read',watch={'nodes':True,'subscriptions':True}))
            self.failure(s)
            result=s.handle(dict(action='read'))
            self.assertEqual(s.active_id,second,(result['watch'],result['error']))
            self.assertEqual(watch.current(s)[0],'Tokyo')
            self.assertTrue(good.requests)


    def test_ip_offline_does_not_block_switch(self):
        s = self.prepared()
        s.select('手动组','A')
        with patch.object(watch,'baseline',side_effect=OSError()), \
                patch.object(watch.dashboard_probe,'probe',side_effect=OSError()), \
                patch.object(s._dashboard,'start',side_effect=RuntimeError()):
            result = s.handle(dict(action='connect',port=0,watch={'ip':True}))
            self.assertTrue(result['connected'])
            result = s.handle(dict(action='select',group='手动组',node='B'))
            self.assertEqual(watch.current(s)[0],'B')
            self.assertEqual(result['dashboard']['ip']['status'],'failed')
            self.assertEqual(result['watch']['previous']['status'],'failed')
            result = s.handle(dict(action='disconnect'))
            self.assertIsNone(result['watch']['origin'])
            self.assertIsNone(result['watch']['previous'])

    def test_manual_change_overrides_proposal(self):
        s = self.connect(extra=True)
        self.monitor(s,{'B':15,'C':55})
        self.failure(s)
        self.assertEqual(s._watch.pending['node'],'B')
        s.handle(dict(action='select',group='手动组',node='C'))
        s.handle(dict(action='read'))
        self.assertIsNone(s._watch.pending)
        self.assertEqual(watch.current(s)[0],'C')

    def test_subs_second_pass_recovers(self):
        s = self.connect(backup=True)
        self.monitor(s,{'Tokyo':50},True)
        original = base.t06.T06API.delay
        def recover(api,node,url,timeout):
            if node=='B' and ('B',watch.TEST_URLS[1]) in self.calls:
                return 160
            return original(api,node,url,timeout)
        with patch.object(base.t06.T06API,'delay',recover):
            self.failure(s)
        self.assertFalse(any(n=='Tokyo' for n,_ in self.calls))
        self.assertIsNone(s._watch.pending)
