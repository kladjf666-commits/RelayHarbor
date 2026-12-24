"""T12.5 offline checks: policy readback, transaction failures, private flow summaries."""
import json
import unittest
from unittest.mock import patch

import test_t09 as base
import dashboard_probe as probes
import xray_home


class Atlas(base.T09Fixture):
    def test_manual_home_speed_survives_unrelated_auto_switch_while_pending(self):
        import test_t07 as system
        doc = base.fixture_doc(extra_rules=['MATCH,手动组']).replace(
            'proxy-groups:\n', 'proxy-groups:\n- {name: Auto, type: url-test, '
            'proxies: [A, B], url: "http://test.invalid/204", interval: 300}\n')
        s = self.prepared(yaml_text=doc)
        adapter = system.FakeSystemProxy(system.initial_states()['autodetect'])
        s.proxy_ctl.adapter = adapter
        s.select('手动组', 'A')
        s.save_residential(self.profile())
        s.set_residential(True, 'rule')
        state = s.connect(0, takeover='system')
        self.assertTrue(state['systemProxy']['confirmRequired'], state['error'])
        atlas = state['atlas']
        cmd = dict(action='speed', nodes=['A','B'], auto=False, home=True,
                   atlasRevision=atlas['revision'], homeRevision=atlas['homeRevision'])
        s.live_groups['Auto']['now'] = 'B'
        self.assertNotEqual(s.state()['atlas']['revision'], atlas['revision'])
        pending = s.handle(cmd)
        self.assertEqual(pending['atlas']['homeDelay']['state'], 'pending')
        for future in s._delay_futures:
            future.result(timeout=5)
        for current in ('A','B'):
            s.live_groups['Auto']['now'] = current
            result = s.state()
            self.assertEqual(result['delayRun']['done'], 3)
            self.assertEqual(result['atlas']['homeDelay']['state'], 'ok')
            self.assertEqual(result['atlas']['homeDelay']['node'], 'A')
        self.assertTrue(result['systemProxy']['confirmRequired'])
        self.assertFalse(adapter.writes())
        self.assertEqual(len(self.core.delay_values), 3)
        s.proxy_cancel()
        self.assertFalse(s.select('手动组', 'B')['error'])
        self.assertIsNone(s.handle(cmd)['atlas']['homeDelay'])
        self.assertEqual(len(self.core.delay_values), 3)

    def test_home_speed_tracks_nested_dialer_choice(self):
        s = self.home()
        groups = [{'name':'root','now':'auto'}, {'name':'auto','now':'A'}]
        with patch.object(s, '_atlas_dialers', return_value={'__rh_home_front':'root'}):
            revision = s._home_speed_route(groups)[2]
            self.assertTrue(revision)
            groups[1]['now'] = 'B'
            self.assertNotEqual(s._home_speed_route(groups)[2], revision)
            groups[1]['now'] = 'root'
            self.assertFalse(s._home_speed_route(groups)[2])

    def test_speed_is_scoped_and_never_uses_direct(self):
        s = self.prepared()
        initial = s.state()
        self.assertEqual(initial['delays'], [])
        request = dict(action='speed', auto=True, home=True, nodes=['DIRECT','A','A','原始','__rh_home_front'],
                       atlasRevision=initial['atlas']['revision'])
        state = s.handle(request)
        self.assertTrue(state['delayRun']['quiet'])
        for future in s._delay_futures:
            future.result(timeout=5)
        state = s.read()
        self.assertEqual([i['node'] for i in state['delays']], ['A'])
        self.assertFalse(state['connected'])
        self.assertEqual(state['systemProxy'], initial['systemProxy'])
        self.assertIsNone(s._delay_host)
        self.assertIsNone(state['atlas']['homeDelay'])
        self.assertEqual(state['notice'], initial['notice'])
        s.set_front('B')
        self.assertEqual(s.handle(request)['delayRun']['id'],state['delayRun']['id'])
        self.assertEqual(self.core.delay_values, [('A',base.standalone.SPEED_URL,5500)])

    def test_speed_home_failure_and_stale_result(self):
        s=self.home()
        self.core.delay_behavior['__rh_home_front']='timeout'
        first=s.state()
        cmd=dict(action='speed',auto=True,home=True,nodes=['A'],atlasRevision=first['atlas']['revision'])
        self.assertTrue(s.handle(cmd)['delayRun']['active'])
        for future in s._delay_futures:
            future.result(timeout=5)
        result=s.read()
        self.assertEqual(result['atlas']['homeDelay']['state'],'timeout')
        self.assertEqual(result['delays'][0]['state'],'ok')
        self.assertEqual(result['atlas']['homeFront'],'A')
        self.assertTrue(result['residential']['loaded'])
        switched=s.set_front('B')
        self.assertIsNone(switched['atlas']['homeDelay'])
        self.assertIsNone(s.handle(cmd)['atlas']['homeDelay'])

    def home(self, mode='global'):
        s = self.connected_normal()
        self.assertFalse(s.save_residential(self.profile())['error'])
        self.assertFalse(s.set_residential(True, mode)['error'])
        return s

    def test_residential_switch_and_stale_click(self):
        s = self.home()
        before = s.state()['atlas']
        self.assertIn('B', before['nodes'])
        cmd = {'action': 'set_front', 'node': 'B', 'atlasRevision': before['revision']}
        state = s.handle(cmd)
        self.assertFalse(state['error'])
        self.assertEqual('B', state['residential']['front'])
        self.assertIn('B', s._atlas_dialers().values())
        cmd['node'] = 'A'
        self.assertTrue(s.handle(cmd)['error'])
        self.assertEqual(s.state()['residential']['front'], 'B')
        self.assertNotIn(base.FAKE_PASSWORD, json.dumps(state['atlas']))

    def test_failed_reload_preserves_front(self):
        s = self.home()
        before = s.state()
        self.core.fail_load_at = self.core.load_calls + 2
        result = s.handle({'action': 'set_front', 'node': 'B',
                           'atlasRevision': before['atlas']['revision']})
        self.assertTrue(result['error'])
        self.assertTrue(result['connected'])
        self.assertEqual('A', result['residential']['front'])
        self.assertEqual('A', next(iter(s._atlas_dialers().values())))

    def test_home_rule_and_probe_ownership(self):
        s = self.home('rule')
        self.assertTrue(s.state()['atlas']['ruleTargets'])
        route = s._dashboard_route(s._group_rows())
        name = next(iter(s._atlas_dialers()))
        meta = {'host': 'ipinfo.io', 'sourceIP': '127.0.0.1', 'sourcePort': '41372',
                'destinationPort': '443', 'inboundPort': str(route[0]), 'processPath': 'not-for-atlas'}
        data = {'connections': [{'metadata': meta, 'chains': [name]}]}
        with patch.object(s.api, 'connections', return_value=data, create=True):
            self.assertTrue(s._atlas_identify(route, 41372))
            self.assertFalse(s._atlas_identify(route, 41373))
            meta['host'] = 'other.invalid'
            self.assertFalse(s._atlas_identify(route, 41372))
            self.assertTrue(s._atlas_identify(route, 41372, 'other.invalid'))
            self.assertFalse(s._atlas_identify(route, 41372, 'chatgpt.com'))
            s._sample_traffic_locked()
            result = s.state()['atlas']
            self.assertEqual(result['flows'], [{'kind': 'home', 'node': '', 'count': 1}])
            self.assertNotIn('not-for-atlas', json.dumps(result))
            self.assertNotIn('other.invalid', json.dumps(result))
            self.assertIsNone(s.disconnect()['atlas']['flows'])

    def test_aggregate(self):
        data = {'connections': [{'chains': x} for x in (
            ['A', 'G'], ['A'], ['HOME', 'B'], ['DIRECT'], ['unknown'], None)]}
        groups = probes.flow_summary(data, {'A', 'B'}, {'HOME': 'B'})
        self.assertEqual({(g['kind'], g['node']): g['count'] for g in groups},
                         {('proxy', 'A'): 2, ('home', 'B'): 1, ('direct', ''): 1, ('unknown', ''): 2})

    def test_coords(self):
        def loc(value):
            return probes.parse_ip(json.dumps({'ip': '8.8.8.8', 'loc': value}).encode())['coords']
        self.assertEqual(loc('34.053,-118.244'), [34.1, -118.2])
        for bad in ('-91,20', '0,181', 'nan,100', None, '34,0<script>'):
            self.assertEqual(loc(bad), [])

    def _switch_pair(self):
        s = self.prepared()
        first = s.active_id
        other = self.dir / 'other.yaml'
        other.write_text(base.fixture_doc().replace('name: B,', 'name: Tokyo,').replace('B]', 'Tokyo]'), encoding='utf8')
        second = s.import_local(other)['activeId']
        self.assertNotEqual(first, second)
        self.assertFalse(s.switch_subscription(first)['error'])
        self.assertFalse(s.select('手动组', 'B')['error'])
        with patch.object(xray_home, 'checked_archive', return_value=b''), patch.object(xray_home, 'PACKAGE', other):
            self.assertFalse(s.save_residential(dict(self.profile(), engine='xray'))['error'])
            self.assertFalse(s.set_residential(True, 'rule')['error'])
        return s, first, second

    def test_switch_offline_without_xray_front(self):
        s, first, second = self._switch_pair()
        reply = s.handle(dict(action='switch', id=second))
        self.assertFalse(reply['error'])
        self.assertEqual(reply['activeId'], second)
        self.assertFalse(reply['connected'])
        self.assertTrue(reply['residential']['enabled'])
        self.assertEqual(reply['frontChoice']['nodes'], ['A','Tokyo'])
        self.assertFalse(reply['frontChoice']['live'])
        self.assertFalse(s._follow_selection(second))
        self.assertNotIn('frontChoice', s.read())
        # Dismissing the picker cannot bypass validation or take over the OS.
        blocked = s.connect(0, 'system')
        self.assertFalse(blocked['connected'])
        self.assertIsNone(s.host)
        self.assertFalse(blocked['systemProxy']['applied'])
        self.assertIn('frontChoice', blocked)
        choice = dict(action='set_front', node='Tokyo', atlasRevision=reply['frontChoice']['revision'])
        self.assertFalse(s.handle(choice)['error'])
        self.assertEqual(s.switch_subscription(first)['residential']['front'], 'B')
        self.assertTrue(s.handle(choice)['error'])
        self.assertEqual(s.switch_subscription(second)['residential']['front'], 'Tokyo')
        self.assertFalse(s.switch_subscription(first)['error'])
        s.close()
        fourth = self.session()
        self.assertEqual(fourth.switch_subscription(second)['residential']['front'], 'Tokyo')

    def test_switch_live_requires_explicit_target_node(self):
        s, first, second = self._switch_pair()
        with patch.object(xray_home.Home, 'start'), patch.object(xray_home.Home, 'verify'), \
                patch.object(xray_home.Home, 'running', True):
            state = s.connect(0)
            self.assertTrue(state['connected'], state['error'])
            previous = s._active_builder
            pick = s.handle(dict(action='switch', id=second))
            self.assertTrue(pick['frontChoice']['live'])
            self.assertEqual(pick['activeId'], first)
            self.assertIs(previous, s._active_builder)
            request = dict(action='switch', id=second, front='Tokyo', frontRevision=pick['frontChoice']['revision'])
            for bad in (dict(front='B'),dict(front='DIRECT'),dict(frontRevision='stale')):
                self.assertTrue(s.handle({**request, **bad})['error'])
                self.assertIs(previous, s._active_builder)
                self.assertEqual(s.active_id, first)
            with patch.object(s, '_apply_with_memory', side_effect=RuntimeError()):
                self.assertTrue(s.handle(request)['error'])
            self.assertFalse(s._follow_selection(second))
            self.assertIs(previous, s._active_builder)
            done = s.handle(request)
            self.assertFalse(done['error'])
            self.assertEqual(done['activeId'], second)
            self.assertEqual(s._active_builder.xray.front, 'Tokyo')
            self.assertEqual(s.switch_subscription(first)['residential']['front'], 'B')
            self.assertEqual(s.switch_subscription(second)['residential']['front'], 'Tokyo')

    def test_xray_archive_validation_and_profile(self):
        s = self.prepared()
        self.assertFalse(s.save_residential(self.profile())['error'])
        candidate = dict(self.profile(password=''), engine='xray')
        with patch.object(xray_home, 'PACKAGE', self.dir / 'bad.zip'):
            self.assertIn('缺少 Xray', s.save_residential(candidate)['error'])
            xray_home.PACKAGE.write_bytes(b'not official')
            self.assertIn('校验失败', s.save_residential(candidate)['error'])
            self.assertEqual(s.state()['residential']['profile']['engine'], 'mihomo')
            self.assertIn('仅支持 HTTP', s.save_residential(dict(candidate, type='https', password='other'))['error'])
            with patch.object(xray_home, 'checked_archive', return_value=b''):
                state = s.save_residential(candidate)
            self.assertNotIn(base.FAKE_PASSWORD, json.dumps(state))
            self.assertEqual(s.residential_store.load()['profile']['password'], base.FAKE_PASSWORD)
            self.assertEqual(s.residential_store.load()['profile']['engine'], 'xray')
            self.assertIn('具体前置', s.set_residential(True)['error'])
            self.assertFalse(s.save_residential(dict(candidate, engine='mihomo'))['error'])

    @unittest.skipUnless(base.os.name == 'nt' and base.CANDIDATE.is_file(), 'Windows local candidate required')
    def test_mihomo_double_hop(self):
        self._double_hop('mihomo')

    @unittest.skipUnless(base.os.name == 'nt' and base.CANDIDATE.is_file()
                         and xray_home.PACKAGE.is_file(), 'Local Xray and Mihomo required')
    def test_xray_double_hop(self):
        self._double_hop('xray')

    def _double_hop(self, engine):
        import base64
        import socket
        import socketserver
        import re

        target = base.t05.StaticServer(base.t05.TargetHandler)
        base.t05.start_server(target)
        self.addCleanup(target.close)
        delay_port=target.server_address[1]
        # The final HTTP proxy echoes a single byte instead of contacting the destination.
        class Echo(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(5)
                first = self.rfile.readline()
                delay=first.startswith(('CONNECT 127.0.0.1:%d ' % delay_port).encode())
                if not delay and not first.startswith(b'CONNECT atlas.test:443 '):
                    return
                auth = b'basic ' + base64.b64encode(('homeuser:' + base.FAKE_PASSWORD).encode())
                valid = False
                for line in self.rfile:
                    if line == b'\r\n':
                        break
                    if line.lower().startswith(b'proxy-authorization:'):
                        value = line.split(b':',1)[1].strip()
                        valid = value[:6].lower() + value[6:] == auth
                if not valid:
                    self.wfile.write(b'HTTP/1.1 407 Proxy Authentication Required\r\n\r\n')
                    return
                self.wfile.write(b'HTTP/1.1 200 OK\r\n\r\n')
                if delay:
                    self.rfile.readline()
                    self.server.requests.append('delay')
                    self.wfile.write(b'HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n')
                    return
                self.wfile.write(self.rfile.read(1))
                try:
                    self.rfile.read(1)
                except (TimeoutError, ConnectionResetError):
                    pass  # The client closes this idle tunnel after sampling.

        home = base.t05.StaticServer(Echo)
        fronts = {n: base.t05.StaticServer(base.t06.T06ForwardHandler, marker=n) for n in ('A','B')}
        for srv in [home] + list(fronts.values()):
            base.t05.start_server(srv)
            self.addCleanup(srv.close)
        doc = re.sub(r'(?ms)^hosts:\n.*?^proxy-groups:', 'proxy-groups:', base.fixture_doc())
        for i, srv in enumerate(fronts.values()):
            srv.target_port = delay_port
            srv.echo_port = home.server_address[1]
            doc = doc.replace('port: %d' % (39002+i), 'port: %d' % srv.server_address[1])
        self.yaml.write_text(doc, encoding='utf-8')
        s = base.standalone.StandaloneSession(base.CANDIDATE, base.CANDIDATE_SHA256,
            base.CANDIDATE_VERSION, data_root=self.data, fetcher=base.t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        self.assertEqual(s.import_local(self.yaml)['status'], 'imported')
        self.assertFalse(s.set_front('A')['error'])
        self.assertFalse(s.save_residential(dict(self.profile(port=home.server_address[1]),engine=engine))['error'])
        self.assertFalse(s.set_residential(True, 'rule' if engine == 'xray' else 'global')['error'])
        state = s.connect(0)
        self.assertTrue(state['connected'], state['error'])
        with patch.object(base.standalone,'SPEED_URL','http://127.0.0.1:%d/delay'%delay_port):
            s.handle(dict(action='speed',auto=True,home=True,nodes=['A'],atlasRevision=state['atlas']['revision']))
            for future in s._delay_futures:
                future.result(timeout=12)
        state=s.read()
        self.assertEqual(state['delays'][0]['state'],'ok')
        self.assertEqual(state['atlas']['homeDelay']['state'],'ok')
        self.assertIn('delay',home.requests)
        if engine == 'xray':
            current = s._active_builder.xray
            self.assertNotIn(base.FAKE_PASSWORD, json.dumps(s.active_result.payload))
            with patch.object(xray_home, 'PACKAGE', self.dir / 'missing.zip'):
                failed = s.set_front('B')
            self.assertTrue(failed['error'])
            self.assertTrue(current.running)
            self.assertEqual(failed['residential']['front'], 'A')
            current.verify(s.host.pid)
            # Unauthenticated local clients cannot use either private listener.
            with socket.create_connection(('127.0.0.1', current.upstream), timeout=3) as check:
                check.sendall(b'CONNECT atlas.test:443 HTTP/1.1\r\nHost: atlas.test:443\r\n\r\n')
                self.assertIn(b'407', check.recv(128))
            with socket.create_connection(('127.0.0.1', current.ingress), timeout=3) as check:
                check.sendall(b'\x05\x01\x00')
                self.assertIn(check.recv(2), (b'', b'\x05\xff'))
            state = s.read()
        for name in ('A', 'B'):
            if name == 'B':
                previous = s._active_builder.xray
                state = s.handle({'action': 'set_front', 'node': name, 'atlasRevision': state['atlas']['revision']})
                self.assertFalse(state['error'])
                if previous:
                    self.assertFalse(previous.running)
            self.assertEqual(state['residential']['front'], name)
            seen = {n: len(v.requests) for n,v in fronts.items()}
            with socket.create_connection(('127.0.0.1', state['port']), timeout=5) as sock:
                sock.sendall(b'CONNECT atlas.test:443 HTTP/1.1\r\nHost: atlas.test:443\r\n\r\n')
                headers = b''
                while not headers.endswith(b'\r\n\r\n'):
                    block = sock.recv(1024)
                    self.assertTrue(block and len(headers)<4096)
                    headers += block
                self.assertIn(b'200', headers)
                sock.sendall(b'R')
                self.assertEqual(sock.recv(1), b'R')
                for n, srv in fronts.items():
                    self.assertEqual(len(srv.requests)-seen[n], int(n==name))
                with patch.object(probes,'IP_HOST','atlas.test'):
                    self.assertTrue(s._atlas_identify(s._dashboard_route(s._group_rows()),sock.getsockname()[1]))
                s._sample_traffic_locked()
                self.assertEqual(s.state()['atlas']['flows'], [{'kind':'home','node':name,'count':1}])
        previous = s._active_builder.xray
        self.assertFalse(s.disconnect()['connected'])
        if previous:
            self.assertFalse(previous.running)
            state = s.connect(0)
            self.assertTrue(state['connected'], state['error'])
            self.assertEqual(state['residential']['profile']['engine'], 'xray')
            self.assertFalse(s.set_residential(False)['error'])
            self.assertFalse(s.save_residential(dict(self.profile(port=home.server_address[1],
                password='wrong-test-only'), engine=engine))['error'])
            state = s.set_residential(True, 'global')
            self.assertFalse(state['error'])
            with socket.create_connection(('127.0.0.1', state['port']), timeout=6) as sock:
                sock.sendall(b'CONNECT atlas.test:443 HTTP/1.1\r\nHost: atlas.test:443\r\n\r\n')
                with sock.makefile('rb') as stream:
                    head = stream.readline(512)
                    if b'200' in head:
                        while stream.readline(512) not in (b'', b'\r\n'):
                            pass
                        sock.sendall(b'R')
                        self.assertEqual(stream.read(1), b'')
            # A failed authoritative CONNECT should stop the independent check after
            # the first pair. Both the target and all proxy listeners are fixtures.
            import diagnostics
            before = {p:p.read_bytes() for p in self.data.rglob('*.bin')}
            with patch.object(base.standalone, 'default_core_path', return_value=base.CANDIDATE), \
                    patch.dict(probes.SITES, {k:'atlas.test' for k in probes.SITES}), \
                    patch.dict(diagnostics.CONTROLS, {k:'atlas.test' for k in diagnostics.CONTROLS}):
                summary = base.standalone.quick_check(self.data)
            self.assertIn('住宅 CONNECT 407', summary)
            self.assertNotIn('YouTube', summary)
            self.assertNotIn(base.FAKE_PASSWORD, summary)
            self.assertEqual(before, {p:p.read_bytes() for p in self.data.rglob('*.bin')})
            current = s._active_builder.xray
            current._proc.kill()
            current._proc.wait(timeout=5)
            state = s.read()
            self.assertFalse(state['connected'])
            self.assertIn('Xray', state['error'])
            self.assertIsNone(current._folder)


class NodeChoice(base.T09Fixture):
    def test_leaf_choice_survives_reconnect(self):
        s = self.prepared(base.fixture_doc(group_members=['A', 'B', 'DIRECT'],
            extra_rules=['DOMAIN,d.test,DIRECT', 'DOMAIN,x.test,REJECT', 'MATCH,手动组']))
        self.assertFalse(s.select('手动组', 'B')['error'])
        self.assertFalse(s.save_residential(self.profile())['error'])
        self.assertFalse(s.set_residential(True, 'rule')['error'])
        self.assertTrue(s.connect(0)['connected'])
        self.assertFalse(s.set_front('A')['error'])
        s.close()
        s = self.session()
        self.assertTrue(s.connect(0)['connected'])
        self.assertEqual(set(s._atlas_dialers().values()), {'A'})
        self.assertIn('DOMAIN,d.test,DIRECT', s.api.payload['rules'])
        self.assertIn('DOMAIN,x.test,REJECT', s.api.payload['rules'])
        self.assertTrue(s.select('手动组', 'DIRECT')['error'])
        self.assertEqual(set(s._atlas_dialers().values()), {'A'})

    def test_pick_and_reopen(self):
        s = self.prepared()
        rev = s.state()['atlas']['revision']
        cmd = dict(action='select', group='手动组', node='A', atlasRevision=rev)
        result = s.handle(cmd)
        self.assertFalse(result['error'])
        self.assertFalse(result['connected'])
        self.assertIsNone(s.host)
        self.assertEqual(result['residential']['front'], 'A')
        self.assertTrue(s.handle(dict(cmd, node='B'))['error'])
        self.assertTrue(s.select('手动组', 'missing')['error'])
        with patch.object(s.store, 'save', side_effect=OSError):
            self.assertTrue(s.select('手动组', 'B')['error'])
        s.close()
        s = self.session()
        self.assertEqual(s.state()['pickedGroup'], '手动组')
        self.assertFalse(s.save_residential(self.profile())['error'])
        self.assertFalse(s.set_residential(True, 'rule')['error'])
        state = s.connect(0)
        self.assertTrue(state['connected'], state['error'])
        self.assertEqual(s.api.groups()['手动组']['now'], 'A')
        self.assertEqual(set(s._atlas_dialers().values()), {'A'})
        self.assertFalse(s.select('手动组','B')['error'])
        self.assertEqual(set(s._atlas_dialers().values()), {'B'})
        self.assertFalse(s.set_residential(True, 'global')['error'])
        self.assertEqual(set(s._atlas_dialers().values()), {'B'})
        self.assertFalse(s.select('手动组','A')['error'])
        self.assertEqual(set(s._atlas_dialers().values()), {'A'})
        self.assertFalse(s.set_residential(False)['error'])
        self.assertFalse(s.set_mode('global')['error'])
        self.assertFalse(s.select('手动组','B')['error'])
        self.assertIn('NETWORK,TCP,B',s.api.payload['rules'])

    @unittest.skipUnless(base.os.name == 'nt' and base.CANDIDATE.is_file()
                         and base.os.environ.get('RH_OFFLINE_VM') == '1', 'offline Windows VM required')
    def test_https_ws_through_residential(self):
        import ssl
        import base64
        import hashlib
        import socketserver
        import re
        cert, key = self.dir / 'local.crt', self.dir / 'local.key'
        # Public test-only identity for a synthetic domain. A loopback IP can
        # trigger the local bypass rules and cannot exercise TLS SNI.
        cert.write_text("""-----BEGIN CERTIFICATE-----
MIIBVjCB/aADAgECAghhRHkgetquxTAKBggqhkjOPQQDAjAVMRMwEQYDVQQDEwph
dGxhcy50ZXN0MB4XDTIwMDEwMTAwMDAwMFoXDTQ1MDEwMTAwMDAwMFowFTETMBEG
A1UEAxMKYXRsYXMudGVzdDBZMBMGByqGSM49AgEGCCqGSM49AwEHA0IABKNMzQ3X
6qIDqFQOwG86DNv+WzmZHAcniM6f7LkLJ3/xcArVzt6C/OnM8aaT5RQNLwO/xAx/
axAnjbw+zaL+nYyjNzA1MBUGA1UdEQQOMAyCCmF0bGFzLnRlc3QwDAYDVR0TAQH/
BAIwADAOBgNVHQ8BAf8EBAMCB4AwCgYIKoZIzj0EAwIDSAAwRQIgE16RMBI97lbh
djmaI7mTo3Zu77wIPsfclHWCZTvjkEQCIQDMkPwYi0QNTDZ7mamq/mrV66kcN0Wr
iH2qxlcVBghvdg==
-----END CERTIFICATE-----
""", encoding='ascii')
        key.write_text("""-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQg1l/ECAVs3FqSoGVV
4hkYiGZykvnV5oBZLyhr2AaolUihRANCAASjTM0N1+qiA6hUDsBvOgzb/ls5mRwH
J4jOn+y5Cyd/8XAK1c7egvzpzPGmk+UUDS8Dv8QMf2sQJ428Ps2i/p2M
-----END PRIVATE KEY-----
""", encoding='ascii')
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        client = ssl.create_default_context(cafile=str(cert))
        seen = []
        tunnels = []
        names = []
        tls.set_servername_callback(lambda sock, name, ctx: names.append(name))

        class LocalExit(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(5)
                connect = self.rfile.readline()
                tunnels.append(connect)
                if not connect.startswith(b'CONNECT atlas.test:'):
                    return
                while self.rfile.readline() not in (b'\r\n', b''):
                    pass
                if self.server.reject:
                    self.wfile.write(b'HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n')
                    return
                self.wfile.write(b'HTTP/1.1 200 OK\r\n\r\n')
                secure = b':443 ' in connect
                with (tls.wrap_socket(self.connection, server_side=True) if secure else self.connection) as peer:
                    data = b''
                    while not data.endswith(b'\r\n\r\n'):
                        buf = peer.recv(4096)
                        if not buf or len(data) > 8192:
                            return
                        data += buf
                    seen.append(data.split(b'\r\n')[0])
                    if data.startswith(b'HEAD '):
                        peer.sendall(b'HTTP/1.1 204 No Content\r\n\r\n')
                        return
                    nonce = re.search(br'Sec-WebSocket-Key: (\S+)', data, re.I)[1]
                    accept = base64.b64encode(hashlib.sha1(nonce + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
                    if b' /invalid ' in data:
                        accept = b'invalid'
                    peer.sendall(b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
                                 b'Connection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')

        home = base.t05.StaticServer(LocalExit)
        home.reject = False
        latency = base.t05.StaticServer(base.t05.TargetHandler)
        fronts = {n: base.t05.StaticServer(base.t06.T06ForwardHandler, marker=n) for n in ('A','B')}
        for srv in [home, latency] + list(fronts.values()):
            base.t05.start_server(srv)
            self.addCleanup(srv.close)
        doc = re.sub(r'(?ms)^hosts:\n.*?^proxy-groups:', 'proxy-groups:',
                     base.fixture_doc(extra_rules=['MATCH,手动组']))
        for i, srv in enumerate(fronts.values()):
            srv.target_port = latency.server_address[1]
            srv.echo_port = home.server_address[1]
            doc = doc.replace('port: %d' % (39002+i), 'port: %d' % srv.server_address[1])
        self.yaml.write_text(doc, encoding='utf-8')
        s = base.standalone.StandaloneSession(base.CANDIDATE, base.CANDIDATE_SHA256,
            base.CANDIDATE_VERSION, data_root=self.data, fetcher=base.t06.NoNetworkFetcher())
        self.addCleanup(s.close)
        self.assertEqual(s.import_local(self.yaml)['status'], 'imported')
        self.assertFalse(s.select('手动组','A')['error'])
        self.assertFalse(s.save_residential(self.profile(port=home.server_address[1]))['error'])
        self.assertFalse(s.set_residential(True,'rule')['error'])
        state = s.connect(0)
        self.assertTrue(state['connected'], state['error'])
        with patch.object(ssl, 'create_default_context', return_value=client):
            for node in ('A','B'):
                if node == 'B':
                    self.assertFalse(s.select('手动组',node)['error'])
                before = len(fronts[node].requests)
                for scheme in ('https','wss','http','ws'):
                    kind = 'ws' if scheme.startswith('ws') else 'http'
                    try:
                        res = probes.test_link(kind, scheme+'://atlas.test/test', s.host.port, s.host.pid)
                    except Exception as exc:
                        self.fail(f'{scheme} via {node}: {exc}, front={fronts[node].requests}, '
                                  f'exit={tunnels}, SNI={names}, requests={seen}')
                    self.assertEqual(res['status'], 'ok', res)
                self.assertEqual(len(fronts[node].requests)-before, 4)
            res = probes.test_link('ws','wss://atlas.test/invalid', s.host.port, s.host.pid)
            self.assertEqual(res['status'], 'handshake')
            with patch.dict(probes.SITES, {'local': 'atlas.test'}):
                self.assertEqual(probes.probe('local',s.host.port,s.host.pid)['http'],204)
        self.assertEqual(len(seen),10)
        self.assertEqual(names, ['atlas.test'] * 6)
        home.reject = True
        # The selected node should remain measurable even if the exit rejects login.
        result = s.delay_start(dict(group='手动组', url='http://atlas.test:%d/delay' % latency.server_address[1]))
        self.assertFalse(result['error'])
        for future in list(s._delay_futures):
            future.result(timeout=15)
        self.assertEqual({r['node']: r['state'] for r in s.state()['delays']}, {'A':'ok', 'B':'ok'})
        self.assertEqual(len(tunnels), 10)
        with patch.object(probes, 'threading') as threads:
            threads.Thread.side_effect = lambda target, **kw: type('Sync', (), {'start': staticmethod(target)})()
            report = s.handle(dict(action='dashboard_probe', target='http', url='https://atlas.test/'))
        self.assertEqual(report['dashboard']['http'], {'status': 'proxy_auth'}, s.host._log_tail(700))
        self.assertNotIn(base.FAKE_PASSWORD, json.dumps(report))
        self.assertFalse(s.disconnect()['connected'])
