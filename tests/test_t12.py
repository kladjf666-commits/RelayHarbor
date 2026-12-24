"""Non-elevated regression checks. No access to the host's live proxy or TUN."""
import json
import unittest
from unittest.mock import patch
import subprocess
from pathlib import Path

import test_t07 as fixtures
import config_model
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
    def test_tun_handoff_disconnect_crash_and_close(self, factory, available):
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

    def test_normal_package_has_only_fixed_tun_bridge(self):
        package = fixtures.t05.PACKAGE
        if not (package / "VERSION-0.3-BETA.txt").exists():
            self.skipTest("requires T12Check")
        self.assertTrue((package / "runtime" / "python.exe").is_file())
        self.assertFalse((package / "RelayHarbor.TunLab.exe").exists())
        helper = package / 'RelayHarbor.Tun.exe'
        self.assertTrue(helper.is_file())
        policy = config_model.yaml.safe_load(subprocess.check_output([str(helper), '--policy']))
        self.assertTrue(policy['tun']['enable'])
        self.assertEqual(policy['tun']['dns-mode'], 'disabled')
        self.assertFalse(policy['allow-lan'])
        self.assertFalse({'listeners', 'external-controller', 'mixed-port', 'proxy-providers'} & policy.keys())
        self.assertEqual(policy['proxies'], [dict(name='LocalRelay', type='socks5',
                                                  server='127.0.0.1', port=17890, udp=True)])
        self.assertFalse(list(Path(package).rglob("*.ps1")))
        self.assertEqual(json.loads((package / "package.json").read_text("utf-8-sig"))["version"], "0.3")


class SwitchTakeover(fixtures.T07Fixture):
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
