"""Non-elevated regression checks. No access to the host's live proxy or TUN."""
import json
import threading
from unittest.mock import Mock
import unittest
from unittest.mock import patch
import subprocess
from pathlib import Path

import test_t07 as fixtures
import config_model
import core_api
import tun_bridge


class TunBoundary(fixtures.T07Fixture):
    def test_unverified_tun_never_falls_back_or_uses_user_launch_fields(self):
        session, _, adapter = self.prepared()
        for request in ("tun", "TUN", {"mode": "tun"}, None, True):
            result = session.handle({"action": "connect", "takeover": request,
                                     "core": "invalid.exe", "confirm": True, "service": "start"})
            self.assertTrue(result["error"])
            self.assertFalse(result["connected"])
            self.assertIsNone(session.host)
            self.assertEqual(adapter.writes(), [])
        self.assertTrue(session.connect(0)["connected"])
        self.assertFalse(session.disconnect()["connected"])

    def test_rejected_switch_keeps_original_proxy_and_owner(self):
        session, _, adapter = self.connected_system()
        before = session.state()
        adapter.reset_calls()
        result = session.connect(0, takeover="tun")
        self.assertIn("TUN", result["error"])
        self.assertEqual(adapter.writes(), [])
        self.assertEqual(result["pid"], before["pid"])
        self.assertTrue(result["systemProxy"]["applied"])
        self.assertFalse(session.disconnect()["connected"])
        self.assertTrue(adapter.writes())

    def test_untrusted_tun_never_reaches_policy(self):
        import routing
        payload = self.yaml.read_text(encoding="utf-8") + (
            "\ntun:\n  enable: true\n  auto-route: true\n  device: fake-device-t12\n")
        with self.assertRaises(config_model.ConfigError) as rejected:
            config_model.parse_and_normalize(payload)
        self.assertIn("tun", str(rejected.exception))
        model = config_model.parse_and_normalize(self.yaml.read_text("utf-8"))
        for deny in (True, False):
            actual = routing.compile_subscription(model, 17890, deny_only=deny)
            self.assertEqual(actual["tun"], {"enable": False})
            self.assertNotIn("fake-device-t12", json.dumps(actual))

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_native_tun_disconnect_crash_and_close(self, factory, available):
        session, core, adapter = self.prepared()
        bridge = factory.return_value
        bridge.interface = 'Ethernet'
        bridge.running = True
        state = session.handle(dict(action='connect', takeover='tun', port=0))
        self.assertTrue(state['tunActive'], state['error'])
        self.assertFalse(state['systemProxy']['applied'])
        adapter.query_script.append('deny')
        refused = session.switch_takeover('system')
        self.assertTrue(refused['error'])
        self.assertTrue(refused['tunActive'])
        self.assertEqual(state['pid'], refused['pid'])
        self.assertEqual(session.host.tun_uplink, bridge.interface)
        bridge.start.assert_called_once_with(session.host)
        self.assertFalse(session.disconnect()['connected'])
        bridge.stop.assert_called_once()
        self.assertTrue(session.connect(0, 'tun')['tunActive'])
        bridge.running = False
        result = session.read()
        self.assertIn('TUN', result['error'])
        self.assertFalse(result['connected'])
        self.assertIsNone(session.host)
        bridge.running = True
        self.assertTrue(session.connect(0, 'tun')['tunActive'])
        session.close()
        self.assertEqual(bridge.stop.call_count, 3)
        self.assertFalse(any(h.running for h in core.hosts))
        self.assertFalse(adapter.writes())

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_tun_cancel_stops_both(self, factory, available):
        session, core, adapter = self.prepared()
        bridge = factory.return_value
        bridge.start.side_effect = tun_bridge.TunError('取消 TUN')
        result = session.connect(0, 'tun')
        self.assertFalse(result['connected'])
        self.assertIn('取消 TUN', result['error'])
        bridge.stop.assert_called_once()
        self.assertFalse(any(h.running for h in core.hosts))
        self.assertFalse(adapter.writes())

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_tun_does_not_compete_with_existing_proxy(self, factory, available):
        session, core, adapter = self.prepared(fixtures.initial_states()['manual'])
        result = session.connect(0, 'tun')
        self.assertFalse(result['connected'])
        self.assertIn('系统代理', result['error'])
        factory.assert_not_called()
        self.assertFalse(adapter.writes())

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_recovery_if_rollback_cannot_verify_routes(self, factory, available):
        s, _, adapter = self.prepared()
        bridge = factory.return_value
        bridge.interface, bridge.index, bridge.dual = 'LAN', 8, True
        bridge.start.side_effect = tun_bridge.TunError('TUN 未就绪')
        bridge.stop.side_effect = tun_bridge.TunError(tun_bridge._reason(8))
        result = s.connect(0, 'tun')
        self.assertFalse(result['connected'])
        self.assertIn('未确认网卡', result['error'])
        self.assertEqual(s._journal_record['phase'], 'restore_pending')
        self.assertFalse(adapter.writes())

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_tun_lost_with_cleanup_error_keeps_journal(self, factory, available):
        s, _, adapter = self.prepared()
        bridge = factory.return_value
        bridge.interface, bridge.index, bridge.dual, bridge.running = 'LAN', 8, True, True
        self.assertEqual(s.connect(0, 'tun')['tunPath'], 'IPv4 + IPv6')
        bridge.running = False
        bridge.stop.side_effect = tun_bridge.TunError(tun_bridge._reason(8))
        result = s.read()
        self.assertFalse(result['connected'])
        self.assertEqual(result['tunPath'], '')
        self.assertIn('原路由', result['error'])
        self.assertEqual(s._journal_record['phase'], 'restore_pending')
        self.assertFalse(adapter.writes())

    def test_normal_package_has_only_fixed_tun_bridge(self):
        package = fixtures.t05.PACKAGE
        if not (package / "VERSION.txt").exists():
            self.skipTest("requires a Windows package")
        self.assertTrue((package / "runtime" / "python.exe").is_file())
        self.assertFalse((package / "RelayHarbor.TunLab.exe").exists())
        self.assertFalse((package / "RelayHarbor.TestTun.exe").exists())
        self.assertFalse((package / "test").exists())
        helper = package / 'RelayHarbor.Tun.exe'
        self.assertTrue(helper.is_file())
        policy = config_model.yaml.safe_load(subprocess.check_output([str(helper), '--policy']))
        self.assertTrue(policy['tun']['enable'])
        self.assertEqual(policy['tun']['dns-mode'], 'disabled')
        self.assertEqual(set(policy), {'tun'})
        self.assertEqual(policy['tun']['route-address'], ['0.0.0.0/1', '128.0.0.0/1','::/1','8000::/1'])
        self.assertNotIn('192.0.2.77/32', str(policy))
        self.assertFalse({'listeners', 'external-controller', 'mixed-port', 'proxy-providers'} & policy.keys())
        self.assertFalse({'rules','proxies','proxy-groups'} & policy.keys())
        self.assertFalse(list(Path(package).rglob("*.ps1")))
        self.assertEqual(json.loads((package / "package.json").read_text("utf-8-sig"))["version"], "1.2.2")


class SwitchTakeover(fixtures.T07Fixture):
    def test_elevation_cancel_keeps_original_core_and_proxy(self):
        s, _, adapter = self.connected_system()
        before = s.host
        saved = s._proxy_record['original']
        adapter.reset_calls()
        with patch('tun_bridge.Supervisor', side_effect=tun_bridge.TunError('取消授权')):
            result = s._promote_tun_locked(saved)
        self.assertIn('取消授权',result['error'])
        self.assertTrue(result['systemProxy']['applied'])
        self.assertIs(s.host,before)
        self.assertFalse(adapter.writes())

    def test_elevation_first_stops_old_before_starting_new(self):
        s, _, _ = self.prepared()
        state = s.connect(0)
        old = s.host
        launcher = Mock()
        def start(port, mode, **kwargs):
            self.assertFalse(old.running)
            self.assertEqual((port,mode),(state['port'],'tun'))
            self.assertIs(kwargs['_launcher'],launcher)
            s.host = Mock(tun_launcher=launcher)
            return {'tunActive':True}
        with patch('tun_bridge.Supervisor',return_value=launcher), patch.object(s,'connect',side_effect=start):
            result = s._promote_tun_locked(None)
        self.assertTrue(result['tunActive'])
        launcher.close.assert_not_called()
        s.host = None

    def test_live_system_local(self):
        s, _, adapter = self.prepared()
        pid = s.connect(0)['pid']
        state = s.handle(dict(action='switch_takeover', takeover='system'))
        self.assertTrue(state['systemProxy']['confirmRequired'])
        self.assertFalse(adapter.writes())
        self.assertTrue(s.proxy_confirm()['systemProxy']['applied'])
        state = s.switch_takeover('local')
        self.assertFalse(state['error'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertEqual(pid, state['pid'])
        self.assertEqual(len(adapter.writes()), 2)

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_switch_confirm_and_cancel(self, factory, available):
        s, _, adapter = self.connected_system()
        pid = s.host.pid
        bridge = factory.return_value
        bridge.interface = 'Ethernet'
        bridge.running = True
        state = s.switch_takeover('tun')
        self.assertTrue(state['tunActive'], state['error'])
        self.assertFalse(state['systemProxy']['applied'])
        self.assertTrue(s.switch_takeover('system')['systemProxy']['confirmRequired'])
        self.assertTrue(s.proxy_cancel()['tunActive'])
        bridge.stop.assert_not_called()
        s.switch_takeover('system')
        state = s.proxy_confirm()
        self.assertFalse(state['tunActive'])
        self.assertTrue(state['systemProxy']['applied'], state['error'])
        self.assertIsNone(s.host.tun_uplink)
        self.assertEqual(s.host.pid, pid)
        bridge.stop.assert_called_once()
        bridge.start.side_effect = tun_bridge.TunError('取消授权')
        state = s.switch_takeover('tun')
        self.assertIn('取消授权', state['error'])
        self.assertTrue(state['systemProxy']['applied'])
        self.assertEqual(s.host.pid, pid)
        self.assertFalse(s.disconnect()['connected'])

    @patch('tun_bridge.available', return_value=True)
    @patch('tun_bridge.Bridge')
    def test_other_proxy_preserved(self, factory, available):
        s, _, adapter = self.connected_system(fixtures.initial_states()['manual'])
        adapter.reset_calls()
        state = s.switch_takeover('tun')
        self.assertIn('系统代理', state['error'])
        self.assertTrue(state['systemProxy']['applied'])
        self.assertFalse(adapter.writes())
        factory.assert_not_called()


class NativeTunTests(unittest.TestCase):
    def test_private_geo_uses_only_owner_acknowledgement(self):
        from types import SimpleNamespace
        import subscriptions
        host = SimpleNamespace(tun_launcher=SimpleNamespace(geo_files={'Country.mmdb'}))
        model = SimpleNamespace(needs_country=True, needs_sites=True)
        with self.assertRaisesRegex(config_model.ConfigError, 'geosite.dat'):
            subscriptions._stage_geo(host, model)
        host.tun_launcher.geo_files.add('geosite.dat')
        subscriptions._stage_geo(host, model)
        host.tun_launcher.geo_files.clear()
        with self.assertRaisesRegex(config_model.ConfigError, 'Country.mmdb'):
            subscriptions._stage_geo(host, model)
        model.needs_country = model.needs_sites = False
        subscriptions._stage_geo(host, model)

    def test_geo_pins_match_elevated_helper(self):
        import subscriptions
        source = (Path(__file__).resolve().parents[1]/'windows'/'TunBridge.cs').read_text('utf8')
        for digest in subscriptions._GEO_FILES.values():
            self.assertIn(digest, source)

    def test_private_geo_receipt(self):
        child = Mock()
        child.poll.return_value = None
        for mask, expected in enumerate([set(), {'Country.mmdb'}, {'geosite.dat'},
                                         {'Country.mmdb','geosite.dat'}]):
            owner = tun_bridge.Supervisor.__new__(tun_bridge.Supervisor)
            owner.child, owner.pid = child, None
            child.stdout.readline.return_value = f'PID 1324 {mask}\n'.encode()
            owner.spawn(12340,12341,'a'*43)
            self.assertEqual(owner.geo_files, expected)
            self.assertEqual(owner.pid, 1324)

    def test_controller_error_identifies_failed_step_only(self):
        response = Mock(status=400)
        response.read.return_value = b'rules[0] private-value: cannot download MMDB'
        error = core_api._controller_failure('PUT', '/configs?force=false', response)
        self.assertIn('GeoIP', str(error))
        self.assertIn('400', str(error))
        self.assertNotIn('private-value', str(error))
        response.read.assert_called_once_with(4096)
        error = core_api._controller_failure('PUT','/proxies/private-value',response)
        self.assertNotIn('private-value', str(error))
        self.assertIn('策略组', str(error))

    def test_native_tun_toggle_uses_owned_controller_and_same_pid(self):
        host = Mock(running=True, pid=701, port=15601, control_port=15602, tun_uplink='LAN')
        host.tun_launcher.pid = 701
        host.tun_launcher.poll.return_value = None
        bridge = tun_bridge.Bridge.__new__(tun_bridge.Bridge)
        bridge.host, bridge.ready, bridge.armed = None, False, False
        bridge.index, bridge.token, bridge.interface = 6, 'A'*64+'4', 'LAN'
        bridge.policy = {'enable':True,'device':'RelayHarborTUN'}
        with patch.object(tun_bridge, '_verify'), patch('core_host._loopback_listener_pid',return_value=701), \
                patch('core_api.CoreAPI') as factory, patch('subprocess.Popen') as spawn:
            bridge.start(host)
            self.assertTrue(bridge.running)
            self.assertEqual(host.tun_policy, bridge.policy)
            bridge.stop()
            self.assertFalse(bridge.running)
            self.assertIsNone(host.tun_policy)
            self.assertEqual([c.args[0] for c in factory.return_value.set_tun.call_args_list],[bridge.policy,None])
            spawn.assert_not_called()
            host.stop.assert_not_called()

    def test_controller_reload_preserves_native_tun_only_on_main(self):
        policy = {'enable':True,'device':'RelayHarborTUN','auto-route':True,'stack':'gvisor',
                  'mtu':1400,'dns-mode':'disabled','route-address':['192.0.2.77/32']}
        host = Mock(tun_uplink='LAN', tun_policy=policy, running=True, pid=728, port=17890,
                    control_port=16790, instance_id='own',control_secret='fixture',expected_version='v1.19.35')
        api = core_api.CoreAPI(host)
        settings = {'interface-name':'LAN','ipv6':True,'tun':policy}
        raw = {'rules':['MATCH,REJECT'],'tun':{'enable':False}}
        with patch.object(api, '_send', side_effect=[None,settings]) as send:
            api.load_config(raw)
            self.assertEqual(json.loads(send.call_args_list[0][0][2]['payload'])['tun'],policy)
            self.assertFalse(raw['tun']['enable'])
        with patch.object(api,'_send',side_effect=[None,dict(settings,tun={'enable':False})]):
            with self.assertRaises(core_api.ControllerProtocolError):
                api.load_config(raw)
        host.tun_policy = None
        with patch.object(api,'_send',side_effect=[None,dict(settings,tun={'enable':False})]) as send:
            api.load_config(raw)
            self.assertFalse(json.loads(send.call_args_list[0][0][2]['payload'])['tun']['enable'])

    def test_shutdown_requires_route_recovery(self):
        host = Mock(pid=101,running=False)
        bridge = tun_bridge.Bridge.__new__(tun_bridge.Bridge)
        bridge.host, bridge.ready, bridge.armed, bridge.pid = host, True, True, 101
        with patch.object(bridge, '_restored', return_value=False):
            with self.assertRaisesRegex(tun_bridge.TunError,'原路由'):
                bridge.stop()
        host.stop.assert_called_once()

    def test_hung_ready_times_out(self):
        child = Mock()
        latch = threading.Event()
        child.stdout.readline.side_effect = lambda limit: latch.wait(3)
        try:
            with self.assertRaisesRegex(tun_bridge.TunError, '超时'):
                tun_bridge._await_ready(child, .04)
        finally:
            latch.set()

    def test_ready_requires_live_process(self):
        child = Mock()
        child.stdout.readline.return_value = b'READY\r\n'
        child.poll.return_value = None
        tun_bridge._await_ready(child, 1)
        for code, reason in [(5, '取消'), (8, '原路由'), (34, 'VPN'), (38, 'IPv6')]:
            child.poll.return_value = child.wait.return_value = code
            with self.assertRaisesRegex(tun_bridge.TunError, reason):
                tun_bridge._await_ready(child, 1)

    def test_uplink_mismatch_stops_reload(self):
        api = core_api.CoreAPI(Mock(tun_uplink='Ethernet', running=True, pid=700, control_port=12345,
                                     instance_id='owned',control_secret='fixture',expected_version='v1.19.35'))
        with patch.object(api, '_send', side_effect=[None, {'interface-name':'Wrong','ipv6':True}]) as send:
            with self.assertRaisesRegex(core_api.ControllerProtocolError, '出口网卡'):
                api.load_config({'rules':['MATCH,REJECT']})
            self.assertEqual(json.loads(send.call_args_list[0][0][2]['payload'])['interface-name'],'Ethernet')
        with self.assertRaises(ValueError):
            api.load_config('mode: direct')

    def test_tun_keeps_xray_on_loopback_without_mutating_rollback(self):
        import xray_home
        local = xray_home.Home('front', 19001, 19002).proxy('home')
        front = dict(name='front', type='http', server='192.0.2.30', port=12345)
        config = dict(proxies=[local, front])
        with patch.object(core_api, '_loopback_alias', return_value='Loopback 1'):
            bound = core_api._bind_tun(config, 'WLAN')
        self.assertEqual(bound['interface-name'], 'WLAN')
        self.assertEqual(bound['proxies'][0]['interface-name'], 'Loopback 1')
        self.assertNotIn('interface-name', bound['proxies'][1])
        self.assertNotIn('interface-name', local)
        self.assertNotIn('interface-name', config)

    def test_wrong_mixed_listener_rejected_before_tun(self):
        host = Mock(running=True,port=15382,pid=725)
        with patch('core_host._loopback_listener_pid',return_value=726), patch('socket.create_connection') as dial:
            with self.assertRaisesRegex(tun_bridge.TunError,'归属'):
                tun_bridge._check_owner(host)
            dial.assert_not_called()
