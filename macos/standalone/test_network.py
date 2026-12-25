"""Exercise the app against temporary SCPreferences and an unprivileged tunnel double."""
from contextlib import ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import plistlib
import socket
import socketserver
import ssl
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parent
APP = Path(sys.argv.pop(1)).resolve()
RES = APP / 'Contents/Resources'
sys.path.insert(0, str(RES))
import backend
import core as core_module
import network
import recovery
import fixtures


class RouteLookup(unittest.TestCase):
    def test_no_route_on_macos(self):
        for code in (0, 1):
            result = subprocess.CompletedProcess([], code, '', 'route: writing to routing socket: not in table\n')
            with patch.object(network.subprocess, 'run', return_value=result) as lookup:
                self.assertEqual(network.ipv6_routes(), (None, None))
                self.assertTrue(lookup.call_args.kwargs['capture_output'])
                self.assertEqual(lookup.call_args.kwargs['env']['LC_ALL'], 'C')
                with self.assertRaisesRegex(backend.CoreError, '未找到 IPv4'):
                    network.route('default')

    def test_valid_route(self):
        result = subprocess.CompletedProcess([], 0, '  interface: en0\n      flags: <UP>\n', '')
        with patch.object(network.subprocess, 'run', return_value=result):
            self.assertEqual(network.route('default'), 'en0')
            self.assertEqual(network.ipv6_routes(), ('en0', 'en0'))

    def test_unknown_route_is_not_absence(self):
        for code, output, error in ((0, '', ''), (0, 'unexpected', ''), (1, '', ''),
                                    (1, '', 'route: Operation not permitted'),
                                    (0, '', 'route: writing to routing socket: Permission denied')):
            result = subprocess.CompletedProcess([], code, output, error)
            with patch.object(network.subprocess, 'run', return_value=result):
                with self.assertRaisesRegex(backend.CoreError, 'IPv6'):
                    network.ipv6_routes()
                with self.assertRaisesRegex(backend.CoreError, 'IPv4'):
                    network.route('default')


class Sessions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.helper = Path(cls.temp.name) / 'proxy-fixture'
        subprocess.run(['xcrun', 'swiftc', '-D', 'FIXTURE', SRC / 'system_proxy.swift', '-o', cls.helper], check=True)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir='/tmp')))
        self.file = self.root / 'fixture.plist'
        self.original = {'wifi': {'HTTPEnable': 0, 'HTTPProxy': 'before', 'HTTPPort': 9100},
                         'ethernet': {'ExceptionsList': ['*.test']}}
        self.save(self.original)
        self.core = backend.Core(self.root, RES / 'mihomo', (RES / 'mihomo.sha256').read_text().strip(),
                                 RES / 'check-socket')
        self.client = backend.Client(self.core, threading.Event(),
                                     backend.Catalog(self.root, RES / 'catalog-vault', os.urandom(32)),
                                     network_enabled=True)
        self.net = self.client.network
        self.stack.enter_context(patch.object(backend, 'TUN_LAB', True))
        self.net.helper = self.helper
        self.net.tun_enabled = True
        def launch_proxy(path, core):
            return subprocess.Popen([self.helper, 'serve-tun' if core else 'serve', path, str(os.getpid()), str(os.getuid())],
                                    cwd=self.root)
        self.proxy_launch = self.stack.enter_context(patch.object(network, 'authorize_proxy', side_effect=launch_proxy))
        self.stack.enter_context(patch.object(network, 'root_peer', return_value=True))
        self.stack.callback(self.net.shutdown)
        self.stack.callback(self.client.browser.close)
        self.stack.callback(self.client.disconnect)
        path = self.root / 'test.yaml'
        path.write_text(json.dumps({'proxies': [dict(name='Example', type='http', server='127.0.0.1', port=61233)],
                                    'proxy-groups': [dict(name='Choose', type='select', proxies=['Example'])],
                                    'rules': ['MATCH,Choose']}))
        self.client.import_source(str(path), 'local')

    def save(self, value):
        self.file.write_bytes(plistlib.dumps(value))

    def snapshot(self):
        return plistlib.loads(self.file.read_bytes())

    def call(self, action, mode='system'):
        self.client.handle(dict(action=action, takeover=mode))
        return self.client.state()

    def test_native_socket_ownership_and_fallback(self):
        self.assertIsNotNone(core_module._socket_check)
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen()
            port = server.getsockname()[1]
            with socket.create_connection(server.getsockname(), timeout=2) as client:
                accepted, remote = server.accept()
                with accepted:
                    for check in (core_module._socket_check, None):
                        with patch.object(core_module, '_socket_check', check):
                            def owns(peer):
                                return core_module.socket_owned(self.core.socket_tool, os.getpid(), port, peer)
                            self.assertTrue(owns(0))
                            self.assertTrue(owns(remote[1]))
                            self.assertFalse(owns(port))
                            self.assertFalse(core_module.socket_owned(self.core.socket_tool, 1, port))
            self.assertFalse(core_module.socket_owned(self.core.socket_tool, os.getpid(), port, remote[1]))
        self.assertFalse(core_module.socket_owned(self.core.socket_tool, os.getpid(), port))

    def test_connect_timing_and_private_workdir(self):
        self.call('connect')
        self.assertTrue((self.core.directory / 'config.yaml').is_file())
        self.assertFalse((self.core.directory / 'mihomo').exists())
        self.assertEqual(self.core.directory.parent, self.root)
        rows = [json.loads(s) for s in self.client.log.path.read_text().splitlines()]
        timing = next(r for r in rows if r['event'] == 'route.timing')
        self.assertTrue(timing['success'])
        self.assertEqual(timing['takeover'], 'system')
        self.assertGreaterEqual(timing['elapsedMs'] + 2,
                                sum(timing[k] for k in ('coreMs','policyMs','takeoverMs')))
        self.assertNotIn('Example', str(timing))
        self.call('disconnect')

    def test_packaging(self):
        self.assertEqual(network.CORE_SHA, self.core.digest)
        self.assertEqual(hashlib.sha256((RES / 'system-proxy').read_bytes()).hexdigest(), network.PROXY_SHA)
        subprocess.run(['/bin/sh', '-n'], input=network.privileged_command(None, "/tmp/quoted' path/control"),
                       text=True, check=True)
        self.assertEqual(hashlib.sha256((RES / 'tun-lease').read_bytes()).hexdigest(), network.LEASE_SHA)
        for binary in [APP, RES / 'tun-lease', RES / 'system-proxy', RES.parent / 'Frameworks/SocketOwner.dylib']:
            subprocess.run(['codesign', '--verify', '--strict', binary], check=True)
        icon = (RES / 'RelayHarbor.icns').read_bytes()
        self.assertEqual(struct.unpack_from('>4sI', icon), (b'icns', len(icon)))
        windows = (SRC.parents[1] / 'assets/RelayHarbor-Beacon.ico').read_bytes()
        for size in (16, 32, 64, 128, 256):
            offset = windows.index(struct.pack('>II', size, size)) - 16
            end = windows.index(b'IEND', offset) + 8
            self.assertTrue(windows[offset:end] in icon, f'Missing Windows icon at {size}px')
        self.assertTrue(network.read(str(RES / 'system-proxy'), 'inspect').strip().isdigit())
        self.core.port, self.core.pid = 12345, os.getpid()
        command = network.privileged_command(self.core, "/tmp/quoted' path/control")
        with patch.object(self.core, 'digest', '0' * 64), self.assertRaises(backend.CoreError):
            network.privileged_command(self.core, '/tmp/rejected')
        self.assertNotIn('mihomo', command)
        self.assertNotIn('Example', command)
        self.assertNotIn('external-controller', command)
        subprocess.run(['/bin/sh', '-n'], input=command, text=True, check=True)

    def test_gate_and_cancel(self):
        self.net.enabled = False
        for mode in ('system', 'tun', 'other'):
            with self.assertRaises(backend.CoreError):
                self.call('connect', mode)
        self.net.enabled = True
        self.assertEqual(self.call('connect', 'local')['takeover'], 'local')
        self.proxy_launch.assert_not_called()
        self.assertEqual(self.snapshot(), self.original)
        self.call('disconnect')
        self.assertFalse(self.net.journal.exists())
        self.call('connect', 'local')
        with self.assertRaises(backend.CoreError):
            self.call('confirm', 'tun')
        self.assertFalse(self.core.running)
        self.assertEqual(self.snapshot(), self.original)

    def test_proxy_round_trip(self):
        state = self.call('connect')
        port = state['port']
        self.assertEqual(state['takeover'], 'system')
        self.assertEqual(state['pending'], 'local')
        self.assertEqual(self.net.journal.stat().st_mode & 0o077, 0)
        for row in self.snapshot().values():
            for kind in ('HTTP', 'HTTPS', 'SOCKS'):
                self.assertEqual((row[kind+'Enable'], row[kind+'Proxy'], row[kind+'Port']), (1, '127.0.0.1', port))
        self.call('status')
        self.assertFalse(self.call('disconnect')['repair'])
        self.assertEqual(self.snapshot(), self.original)

    def test_preserve_external_edits(self):
        self.call('connect')
        edit = self.snapshot()
        edit['wifi'].update(HTTPProxy='changed', HTTPPort=9999, ExceptionsList=['*.local'])
        edit['usb'] = {'HTTPEnable': 0}
        self.save(edit)
        with self.assertRaises(backend.CoreError):
            self.call('status')
        self.assertFalse(self.core.running)
        self.assertEqual(self.snapshot(), dict(self.original, wifi=dict(HTTPEnable=1, HTTPProxy='changed',
                        HTTPPort=9999, ExceptionsList=['*.local']), usb=edit['usb']))

    def test_auto_proxy_refused(self):
        for key in ('ProxyAutoConfigEnable', 'ProxyAutoDiscoveryEnable'):
            config = dict(self.original, managed={key: 1})
            self.save(config)
            with self.assertRaisesRegex(backend.CoreError, 'PAC'):
                self.call('connect')
            self.assertEqual(self.snapshot(), config)
            self.assertFalse(self.net.journal.exists())

    def test_crash_missing_service_then_repair(self):
        self.call('connect')
        self.net.agent.kill()
        self.net.agent.wait()
        with self.assertRaises(backend.CoreError):
            self.call('status')
        current = self.snapshot()
        self.save({'wifi': current['wifi']})
        with self.assertRaises(backend.CoreError):
            self.call('repair')
        self.assertTrue(self.net.status()['repair'])
        self.assertEqual(self.snapshot()['wifi'], self.original['wifi'])
        self.save(dict(self.snapshot(), ethernet=current['ethernet']))
        self.assertFalse(self.call('repair')['repair'])
        self.assertEqual(self.snapshot(), self.original)

    def test_vpn_proxy_and_route_conflicts(self):
        for response in (['* (Connected)'], ['(Connecting)'], ['', 'HTTPEnable : 1'],
                         ['', '']):
            with patch.object(network, 'read', side_effect=response), patch.object(network, 'route', return_value='utun6'), self.assertRaises(backend.CoreError):
                self.call('connect', 'tun')
        with self.assertRaises(backend.CoreError):
            self.net.prepare('tun', True)
        with patch.object(network, 'network_state', return_value=('en0', '192.0.2.2')), \
                patch.object(network, 'routes', return_value={'en0','utun2'}), self.assertRaises(backend.CoreError):
            self.call('connect', 'tun')
        self.assertFalse(self.core.running)

    def fake_network(self, before=(None, None), after=('utun7', 'utun7')):
        self.start = self.root / 'started'
        self.state = self.stack.enter_context(patch.object(network, 'network_state', return_value=('en0','192.0.2.2')))
        self.stack.enter_context(patch.object(network, 'ipv6_routes', side_effect=lambda:
                                    after if self.start.exists() else before))
        self.stack.enter_context(patch.object(network, 'interfaces', return_value={'en0', 'utun1'}))
        self.stack.enter_context(patch.object(network, 'routes', side_effect=lambda:
                                    {'utun7'} if self.start.exists() else {'en0'}))
        self.stack.enter_context(patch.object(network, 'root_peer', return_value=True))
        self.stack.enter_context(patch.object(network, 'device_name', return_value='utun7'))
        child = self.root / 'tun-lease'
        child.write_text("""#!/usr/bin/python3 -I
import os, socket, struct, sys
from pathlib import Path
assert os.getuid() != 0 and len(sys.argv) == 3
assert 1280 <= int(sys.argv[1]) <= 1500 and 0 <= int(sys.argv[2]) <= 3
a, b = socket.socketpair(type=socket.SOCK_DGRAM)
b.close()
channel = socket.socket(fileno=0)
Path('started').touch()
try:
    channel.sendmsg([b'DEVICE utun7\\n'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, struct.pack('i', a.fileno()))])
    channel.recv(1)
finally:
    Path('started').unlink()
""")
        child.chmod(0o700)
        self.launch = self.proxy_launch
        self.stack.callback(self.client.disconnect)

    def start_tun(self, **options):
        self.fake_network(**options)
        state = self.call('connect', 'tun')
        self.launch.assert_called_once()
        self.assertTrue(self.core.api.configs()['tun']['auto-detect-interface'])
        self.assertEqual((state['pending'], state['takeover'], state['tunDevice']), ('local', 'tun', 'utun7'))
        self.assertTrue(state['tunLab'])
        self.assertTrue(self.start.exists())
        self.assertEqual(self.call('status')['takeover'], 'tun')

    def test_tun_ipv4_only(self):
        self.start_tun(after=(None, None))
        self.assertFalse(self.call('status')['tunIPv6'])
        self.assertFalse(self.call('disconnect')['networkWarning'])
        self.assertFalse(self.start.exists())

    def test_tun_ipv6_required_when_present(self):
        self.start_tun(before=('en0', 'en0'))
        self.assertTrue(self.call('status')['tunIPv6'])
        self.assertFalse(self.call('disconnect')['networkWarning'])
        with patch.object(network, 'routes', return_value={'utun7'}), \
                patch.object(network, 'ipv6_routes', return_value=(None, None)):
            self.assertIsNone(self.net._tunnel_routes())

    def test_tun_partial_ipv6_before_connect(self):
        self.fake_network(before=('en0', None))
        with self.assertRaisesRegex(backend.CoreError, '分流路由'):
            self.call('connect', 'tun')
        self.launch.assert_not_called()

    def test_tun_ipv6_lost_after_connect(self):
        self.start_tun()
        with patch.object(network, 'ipv6_routes', return_value=(None, None)), \
                self.assertRaisesRegex(backend.CoreError, '路由已改变'):
            self.call('status')
        self.assertFalse(self.core.running or self.start.exists())

    def test_tun_ipv6_appears_outside_tunnel(self):
        self.start_tun(after=(None, None))
        with patch.object(network, 'ipv6_routes', side_effect=lambda:
                          ('en0', 'en0') if self.start.exists() else (None, None)), \
                self.assertRaisesRegex(backend.CoreError, '路由已改变'):
            self.call('status')
        self.assertFalse(self.core.running or self.start.exists())

    def test_tun_standard_build_cannot_launch(self):
        self.fake_network()
        with patch.object(backend, 'TUN_LAB', False), self.assertRaisesRegex(backend.CoreError, '未开放'):
            self.call('connect', 'tun')
        self.launch.assert_not_called()
        self.assertFalse(self.core.running)

    def test_tun_blocked_when_app_policy_present(self):
        self.fake_network()
        self.client.settings['apps'] = [dict(path='/tmp/fixture', policy='residential')]
        with self.assertRaisesRegex(backend.CoreError, '应用分流'):
            self.call('connect', 'tun')
        self.launch.assert_not_called()
        self.assertFalse(self.core.running)

    def test_tun_uplink_changed_during_authorization(self):
        self.fake_network()
        self.state.side_effect = [('en0', '192.0.2.2'), ('en0', '192.0.2.2'), ('en1', '192.0.2.3')]
        with self.assertRaisesRegex(backend.CoreError, '授权期间网络已改变'):
            self.call('connect', 'tun')
        self.launch.assert_called_once()
        self.assertFalse(self.start.exists() or self.core.running)

    def test_direct_probe_seals_before_takeover(self):
        self.fake_network()
        events = []
        original = self.net.before_takeover
        def seal():
            events.append((self.snapshot(), self.start.exists()))
            original()
        self.net.before_takeover = seal
        for mode in ('system', 'tun'):
            self.call('connect', mode)
            self.assertEqual(events, [(self.original, False)])
            events.clear()
            self.call('disconnect')

    def test_toggle_system_tun_reuses_session(self):
        self.fake_network()
        for mode in ('system', 'tun', 'system', 'tun'):
            self.assertEqual(self.call('connect', mode)['takeover'], mode)
            state = self.call('disconnect')
            self.assertTrue(state['helperReady'])
            self.assertFalse(state['networkWarning'] or self.start.exists())
            self.assertEqual(self.snapshot(), self.original)
        self.proxy_launch.assert_called_once()
        self.net.shutdown()
        self.assertFalse(self.net.status()['helperReady'])

    def test_switch_while_connected(self):
        self.fake_network()
        # Mixed's TCP listener must bind an assigned address even on a mock fd.
        self.core.fake_range = '127.0.0.1/16'
        self.client.handle(dict(action='select', group='Choose', node='Example'))
        self.client.handle(dict(action='residential-profile', profile=dict(
            type='socks5', server='127.0.0.1', port=61111, username='fixture', password='dummy')))
        self.client.handle(dict(action='residential', enabled=True, mode='rule', node='Example'))
        initial = self.call('connect', 'system')
        with patch.object(network, 'system_dns', side_effect=lambda:
                          ['198.18.0.2'] if self.start.exists() else ['127.0.0.1']):
            for mode in ('tun', 'system', 'local', 'tun', 'local', 'system'):
                self.client.automation.remember([dict(node='Example', status='failed')])
                self.client.handle(dict(action='switch-takeover', takeover=mode, tunDNS=True,
                                        tunStack=1, tunMTU=1390))
                state = self.call('status')
                self.assertEqual((state['connected'], state['takeover'], state['port']),
                                 (True, mode, initial['port']))
                self.assertTrue(self.core.owns(initial['port']))
                self.assertTrue(state['residentialEnabled'])
                self.assertEqual(state['front'], 'Example')
                self.assertFalse(state['delays'] or state['networkWarning'])
                self.assertEqual(state['tunDNS'], mode == 'tun')
                self.assertEqual(self.start.exists(), mode == 'tun')
                self.assertEqual(self.snapshot() == self.original, mode != 'system')
                plan = self.core.api.configs()
                self.assertFalse(plan.get('interface-name'))
                self.assertEqual(plan['tun']['enable'], mode == 'tun')
                if mode == 'tun':
                    self.assertTrue(plan['tun']['auto-detect-interface'])
                    self.assertEqual((plan['tun']['stack'].lower(), plan['tun']['mtu']), ('mixed', 1390))
        self.call('disconnect')
        self.assertEqual(self.snapshot(), self.original)
        self.launch.assert_called_once()

    def test_switch_failure_restores_previous(self):
        self.fake_network()
        self.call('connect')
        original, pid = self.snapshot(), self.core.pid
        with self.assertRaisesRegex(backend.CoreError, '协议栈'):
            self.client.handle(dict(action='switch-takeover', takeover='tun', tunStack=-1))
        self.assertEqual(self.snapshot(), original)
        (self.root / 'tun-lease').write_text('#!/bin/sh\nexit 10\n')
        with self.assertRaisesRegex(backend.CoreError, '恢复原接管'):
            self.call('switch-takeover', 'tun')
        self.assertEqual(self.call('status')['takeover'], 'system')
        self.assertEqual(self.core.pid, pid)
        self.assertEqual(self.snapshot(), original)
        self.assertFalse(self.core.api.configs().get('interface-name'))
        self.launch.assert_called_once()

    def test_switch_rejects_unsafe_restore(self):
        self.start_tun()
        with patch.object(network, 'routes', return_value={'utun7'}), self.assertRaisesRegex(
                backend.CoreError, '无法确认'):
            self.call('switch-takeover', 'system')
        self.assertFalse(self.core.running or self.start.exists())
        self.assertEqual(self.snapshot(), self.original)

    def test_domain_nodes_under_tun(self):
        self.fake_network()
        dns = self.stack.enter_context(socketserver.UDPServer(('127.0.0.1', 0), fixtures.NodeDNS))
        dns.queries = []
        threading.Thread(target=dns.serve_forever, args=(.05,), daemon=True).start()
        self.stack.callback(dns.shutdown)
        front = self.stack.enter_context(fixtures.local_server(fixtures.DelayFront))
        upstream = '127.0.0.1:%d' % dns.server_address[1]
        self.stack.enter_context(patch.object(network, 'system_dns', side_effect=lambda:
                                 ['198.18.0.2'] if self.start.exists() else [upstream]))
        for enabled, servers in [(False, ['rcode://refused']), (True, ['dhcp://system']), (True, [upstream])]:
            path = self.root / 'domain.yaml'
            path.write_text(json.dumps({
                'proxies': [dict(name=n, type='http', server=n + '.test', port=front.server_port)
                            for n in ('node1', 'node2')],
                'dns': dict(enable=enabled, nameserver=servers),
                'proxy-groups': [dict(name='Select', type='select', proxies=['node1', 'node2'])],
                'rules': ['MATCH,Select']}))
            self.client.import_source(str(path), 'local')
            self.client.handle(dict(action='connect', takeover='tun', tunDNS=True))
            self.client.handle(dict(action='measure-all', url='http://127.0.0.1:12345/delay'))
            self.client.automation.manual.thread.join(6)
            state = self.call('status')
            self.assertCountEqual([(r['node'], r['status']) for r in state['delays']],
                                  [('node1', 'success'), ('node2', 'success')])
            self.assertTrue({'node1.test', 'node2.test'}.issubset(dns.queries))
            self.call('disconnect')
            dns.queries.clear()

    def test_switch_with_residential_https_and_delays(self):
        self.fake_network()
        context = fixtures.certificate(self.root)
        page = self.stack.enter_context(fixtures.local_server(fixtures.WebPage, context))
        home = self.stack.enter_context(fixtures.local_server(fixtures.AuthSOCKS))
        home.page = page

        class Front(fixtures.DelayFront):
            def do_CONNECT(self):
                self.send_response(200)
                self.end_headers()
                if self.path == f'home.test:{home.server_port}':
                    fixtures.relay_page(self.connection, self.server)
                elif self.path == 'page.test:443':
                    fixtures.relay_page(self.connection, home)

        front = self.stack.enter_context(fixtures.local_server(Front))
        front.page = home
        ca = (self.root / 'ca.pem').read_text()
        load = backend.DarwinAPI.load_config
        def with_ca(api, payload, **kwargs):
            return load(api, dict(payload, tls={'custom-certifactes': [ca]}), **kwargs)
        self.stack.enter_context(patch.object(backend.DarwinAPI, 'load_config', with_ca))
        self.stack.enter_context(patch.object(backend, 'CHECK_URL', 'https://page.test/generate_204'))
        self.stack.enter_context(patch.object(network, 'system_dns', side_effect=lambda:
                                 ['198.18.0.2'] if self.start.exists() else ['127.0.0.1']))
        path = self.root / 'home.yaml'
        path.write_text(json.dumps({
            'proxies': [dict(name='Example', type='http', server='front.test', port=front.server_port)],
            'hosts': {'front.test': '127.0.0.1'},
            'proxy-groups': [dict(name='Choose', type='select', proxies=['Example'])],
            'rules': ['MATCH,Choose']}))
        self.client.import_source(str(path), 'local')
        self.client.handle(dict(action='select', group='Choose', node='Example'))
        self.client.handle(dict(action='residential-profile', profile=dict(
            type='socks5', server='home.test', port=home.server_port, username='fixture', password='dummy')))
        self.client.handle(dict(action='residential', enabled=True, mode='rule', node='Example'))
        port = self.call('connect')['port']
        for mode in ('system', 'tun', 'local', 'tun', 'system'):
            if self.net.mode != mode:
                self.client.handle(dict(action='switch-takeover', takeover=mode, tunDNS=True))
            self.assertEqual(self.call('status')['takeover'], mode)
            self.client.handle(dict(action='measure-all', url=backend.CHECK_URL))
            self.client.automation.manual.thread.join(8)
            state = self.call('status')
            self.assertEqual(state['delays'][0]['status'], 'success')
            self.assertEqual(state['homeDelay']['status'], 'success')
            accepted = home.accepted
            conn = http.client.HTTPSConnection('127.0.0.1', port, timeout=4,
                                              context=ssl.create_default_context(cadata=ca))
            conn.set_tunnel('page.test', 443)
            try:
                conn.request('GET', '/', headers={'Host': 'page.test', 'Connection': 'close'})
                with conn.getresponse() as reply:
                    self.assertEqual((reply.status, reply.read()), (200, b'PAGE'))
            finally:
                conn.close()
            self.assertEqual(home.accepted, accepted + 1)
        self.call('disconnect')
        self.launch.assert_called_once()

    @unittest.skipUnless((RES / 'xray').is_file(), 'optional Xray missing')
    def test_system_xray_time_to_first_page(self):
        """Check the whole local path, including a fresh TLS response after each switch."""
        context = fixtures.certificate(self.root)
        trust = ssl.create_default_context(cafile=str(self.root / 'ca.pem'))
        page = self.stack.enter_context(fixtures.local_server(fixtures.WebPage, context))
        home = self.stack.enter_context(fixtures.local_server(fixtures.AuthHTTP))
        home.page = page

        class Front(fixtures.DelayFront):
            def do_CONNECT(self):
                if self.path != f'home.test:{home.server_port}':
                    self.send_error(502)
                    return
                self.server.accepted += 1
                self.send_response(200)
                self.end_headers()
                fixtures.relay_page(self.connection, self.server)

        fronts = [self.stack.enter_context(fixtures.local_server(Front)) for _ in range(2)]
        for front in fronts:
            front.page = home
        path = self.root / 'wide.yaml'
        names = [f'node{i:03}' for i in range(105)]
        path.write_text(json.dumps({
            'proxies': [dict(name=n, type='http', server='127.0.0.1', port=fronts[int(i > 0)].server_port)
                        for i, n in enumerate(names)],
            'proxy-groups': [dict(name='Switch', type='select', proxies=names)],
            'rules': ['GEOSITE,gfw,Switch', 'GEOIP,CN,DIRECT,no-resolve', 'MATCH,Switch']}))
        self.client.import_source(str(path), 'local')
        self.client.handle(dict(action='residential-profile', profile=dict(
            type='http', engine='xray', server='home.test', port=home.server_port,
            username='fixture', password='dummy')))
        self.client.handle(dict(action='residential', enabled=True, mode='rule', node=names[0]))
        for i in range(3):
            for j in range(2):
                index = (i + j) % 2
                count, accepted = fronts[index].accepted, home.accepted
                started = time.monotonic()
                if not j:
                    port = self.call('connect')['port']
                else:
                    self.client.handle(dict(action='front', node=names[index]))
                ready = time.monotonic()
                conn = http.client.HTTPSConnection('127.0.0.1', port, timeout=4, context=trust)
                conn.set_tunnel('page.test', 443)
                try:
                    conn.request('GET', '/', headers={'Host': 'page.test', 'Connection': 'close'})
                    with conn.getresponse() as response:
                        self.assertEqual((response.status, response.read()), (200, b'PAGE'))
                finally:
                    conn.close()
                elapsed = time.monotonic() - started
                self.assertGreater(fronts[index].accepted, count)
                self.assertGreater(home.accepted, accepted)
                if os.environ.get('RELAY_TEST_TIMING'):
                    print('front' if j else 'connect', f'ready {ready-started:.3f}s HTTPS {elapsed:.3f}s')
            self.call('disconnect')
            self.assertEqual(self.snapshot(), self.original)

    def test_single_core_http_home_and_recheck(self):
        self.fake_network()
        context = fixtures.certificate(self.root)
        page = self.stack.enter_context(fixtures.local_server(fixtures.WebPage, context))
        home = self.stack.enter_context(fixtures.local_server(fixtures.AuthHTTP))
        home.page = page

        class Front(fixtures.DelayFront):
            def do_CONNECT(self):
                self.send_response(200)
                self.end_headers()
                fixtures.relay_page(self.connection, home if self.path == 'page.test:443' else self.server)

        front = self.stack.enter_context(fixtures.local_server(Front))
        front.page = home
        ca = (self.root / 'ca.pem').read_text()
        load = backend.DarwinAPI.load_config
        def with_ca(api, payload, **kwargs):
            return load(api, dict(payload, tls={'custom-certifactes': [ca]}), **kwargs)
        self.stack.enter_context(patch.object(backend.DarwinAPI, 'load_config', with_ca))
        self.stack.enter_context(patch.object(backend, 'CHECK_URL', 'https://page.test/generate_204'))
        path = self.root / 'native.yaml'
        path.write_text(json.dumps({
            'proxies': [dict(name='Front', type='http', server='127.0.0.1', port=front.server_port)],
            'proxy-groups': [dict(name='Choose', type='select', proxies=['Front'])],
            'rules': ['MATCH,Choose']}))
        self.client.import_source(str(path), 'local')
        self.client.handle(dict(action='residential-profile', profile=dict(
            type='http', engine='xray', server='home.test', port=home.server_port,
            username='fixture', password='dummy')))
        with patch.object(self.core, 'start', wraps=self.core.start) as start, \
                patch.object(backend.bridge.DarwinHome, 'start', side_effect=AssertionError('Xray started')), \
                patch.object(backend, 'Core', side_effect=AssertionError('extra Mihomo')):
            self.call('connect', 'tun')
            pid = self.core.pid
            for _ in range(2):
                self.client.handle(dict(action='check-residential', group='Choose'))
                state = self.call('status')
                self.assertEqual(state['residentialCheck']['result'], 'passed')
                self.assertTrue(state['autoFront'])
                self.assertEqual(state['currentNode'], 'Front')
                self.assertEqual(self.core.pid, pid)
                self.assertEqual(len(list(self.root.glob('core-*'))), 1)
                self.assertFalse(self.client.session.confirmed_policy.xray)
            self.assertEqual(self.client.settings['residential']['engine'], 'xray')
            self.assertEqual(home.accepted, 2)
            start.assert_called_once()

    def test_single_core_backup_subscription(self):
        self.fake_network()
        initial = self.client.active
        front = self.stack.enter_context(fixtures.local_server(fixtures.DelayFront))
        path = self.root / 'backup.yaml'
        path.write_text(json.dumps({
            'proxies': [dict(name='Reserve', type='http', server='127.0.0.1', port=front.server_port)],
            'proxy-groups': [dict(name='Backup', type='select', proxies=['Reserve'])],
            'rules': ['MATCH,Backup']}))
        self.client.import_source(str(path), 'local')
        backup = self.client.active
        self.client.handle(dict(action='activate', subscription=initial))
        self.call('connect', 'tun')
        pid = self.core.pid
        auto = self.client.automation
        auto.options.update(nodes=True, subscriptions=True, ip=False, speed=False)
        auto.allowed = True
        auto.review = True
        auto.due = 0
        with patch.object(backend.automation, 'TARGETS', ('http://127.0.0.1:12345/delay',)), \
                patch.object(backend.automation, 'Core', side_effect=AssertionError('extra Mihomo')):
            self.call('status')
            auto.jobs['health'][2].join(8)
            state = self.call('status')
            self.assertEqual((state['active'], state['currentNode']), (backup, 'Reserve'))
            self.assertEqual(self.core.pid, pid)
            self.assertEqual(len(list(self.root.glob('core-*'))), 1)

    def test_tun_options(self):
        self.fake_network()
        for options in ({'tunMTU': 1600}, {'tunStack': -1}, {'tunDNS': 'yes'}, {'tunStack': True}):
            with self.assertRaises(backend.CoreError):
                self.client.handle(dict(action='connect', takeover='tun', **options))
        self.launch.assert_not_called()
        for stack in range(3):
            for dns in (0, 32123):
                plan = recovery.tun_candidate(12345, vpn_active=False, protected_apps=False,
                                             dns=dns, mtu=1420, stack=stack)
                self.assertEqual(plan['tun']['stack'], ('gvisor','mixed','system')[stack])
                self.assertEqual(plan['tun']['dns-mode'], 'disabled')
                self.assertFalse(plan['tun']['recvmsgx'])
                self.assertEqual(plan['tun']['dns-hijack'], ['any:53'] if dns else [])
                self.assertEqual(plan['dns']['enable'], bool(dns))
                file = self.root / 'syntax.yaml'
                self.assertTrue(plan['tun']['auto-detect-interface'])
                self.assertNotIn('proxies', plan)
                file.write_text(json.dumps(plan))
                result = subprocess.run([self.core.binary, '-t', '-d', self.root, '-f', file],
                                        cwd=self.root, env={'HOME': str(self.root)}, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_tun_dns_session(self):
        self.fake_network()
        # Mixed's TCP listener must bind an assigned address even on a mock fd.
        self.core.fake_range = '127.0.0.1/16'
        with patch.object(network, 'system_dns', side_effect=lambda:
                          ['198.18.0.2'] if self.start.exists() else ['127.0.0.1']):
            self.client.handle(dict(action='connect', takeover='tun', tunDNS=True, tunMTU=1390, tunStack=1))
            state = self.call('status')
            self.assertTrue(state['tunDNS'])
            config = self.core.api.configs()['tun']
            self.assertEqual(config['mtu'], 1390)
            self.assertEqual(config['stack'].lower(), 'mixed')
            self.assertGreater(config['file-descriptor'], 2)
            self.client.live = self.client._apply(self.client.profile)
            self.assertEqual(config, self.core.api.configs()['tun'])
            self.assertTrue(self.call('status')['tunDNS'])
            self.assertFalse((self.root / 'config.yaml').exists())
            self.assertFalse(self.call('disconnect')['networkWarning'])
            self.assertFalse(self.start.exists())
            self.assertIsNone(self.core.tun_dns_servers)

    def test_tun_backend_eof(self):
        self.start_tun()
        self.net.shutdown()
        self.assertFalse(self.start.exists())
        self.client.disconnect()
        self.assertFalse(self.net.warning)

    def test_tun_start_errors_and_retry(self):
        self.fake_network()
        child = self.root / 'tun-lease'
        working = child.read_text()
        for code, reason in [(10, '写入 TUN 路由'), (11, '临时 DNS'), (12, '配置 utun'), (13, '传递虚拟网卡')]:
            child.write_text(f"#!/bin/sh\necho private-data >&2\nexit {code}\n")
            with self.assertRaisesRegex(backend.CoreError, reason) as error:
                self.call('connect', 'tun')
            self.assertNotIn('private-data', str(error.exception))
            self.assertFalse(self.core.running or (self.root / 'config.yaml').exists())
        child.write_text(working)
        self.assertEqual(self.call('connect', 'tun')['tunDevice'], 'utun7')
        self.assertFalse(self.call('disconnect')['networkWarning'])
        self.launch.assert_called_once()

    def test_tun_descriptor_mismatch(self):
        self.fake_network()
        with patch.object(network, 'device_name', return_value='utun9'), self.assertRaisesRegex(
                backend.CoreError, '回读不符'):
            self.call('connect', 'tun')
        self.assertFalse(self.core.running or self.start.exists())

    def test_tun_attach_failure_restores_original(self):
        self.fake_network()
        port = self.call('connect')['port']
        start = self.core.start
        def fail(port, tun=None, lease=None):
            if tun:
                raise backend.CoreError('模拟内核失败')
            return start(port)
        with patch.object(self.core, 'start', side_effect=fail), self.assertRaisesRegex(
                backend.CoreError, '已恢复原接管'):
            self.call('switch-takeover', 'tun')
        self.assertEqual(self.call('status')['takeover'], 'system')
        self.assertTrue(self.core.owns(port))
        self.assertFalse(self.start.exists())
        self.launch.assert_called_once()

    def test_tun_datagram_dns(self):
        # A Darwin utun frame starts with a four-byte address family. Exercise
        # the real gVisor input and DNS response without routing a host packet.
        self.assertNotEqual(os.getuid(), 0)
        plan = recovery.tun_candidate(22222, vpn_active=False, protected_apps=False, dns=22223)
        self.assertEqual(plan['tun']['dns-mode'], 'disabled')
        tun, client = socket.socketpair(type=socket.SOCK_DGRAM)
        with tun, client:
            self.assertGreater(tun.fileno(), 0)
            plan['tun'].update({'file-descriptor': tun.fileno(), 'auto-route': False})
            file = self.root / 'frame.json'
            file.write_text(json.dumps(plan))
            with subprocess.Popen([self.core.binary, '-d', self.root, '-f', file], cwd=self.root,
                                  pass_fds=(tun.fileno(),), env={'HOME': str(self.root)},
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
                try:
                    dns = struct.pack('!6H', 123, 256, 1, 0, 0, 0) + b'\x0brelayharbor\x04test\x00\x00\x01\x00\x01'
                    udp = struct.pack('!4H', 45320, 53, len(dns) + 8, 0) + dns
                    hdr = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(udp), 42, 0, 64, 17, 0,
                                      socket.inet_aton('198.18.0.1'), socket.inet_aton('198.18.0.2'))
                    total = sum(struct.unpack('!10H', hdr))
                    while total >> 16:
                        total = (total & 65535) + (total >> 16)
                    hdr = hdr[:10] + struct.pack('!H', 65535 - total) + hdr[12:]
                    client.settimeout(4)
                    client.send(struct.pack('!I', socket.AF_INET) + hdr + udp)
                    reply = client.recv(4096)
                    self.assertEqual(reply[24:28], struct.pack('!HH', 53, 45320))
                    self.assertEqual(reply[32:34], dns[:2])
                    self.assertEqual(reply[-4:-2], bytes([198, 18]))
                finally:
                    child.terminate()
                    child.wait(timeout=4)

    def test_tun_reconnect(self):
        self.start_tun()
        self.assertIsNone(self.call('disconnect')['tunDevice'])
        self.assertEqual(self.call('connect', 'tun')['takeover'], 'tun')
        self.assertEqual(self.launch.call_count, 1)
        self.assertFalse(self.call('disconnect')['networkWarning'])
        self.assertFalse(self.start.exists())

    def test_lease_disconnect(self):
        self.start_tun()
        state = self.call('disconnect')
        self.assertFalse(self.start.exists())
        self.assertFalse(state['networkWarning'])
        self.assertIsNone(self.core.tun)

    def test_switch_network(self):
        self.start_tun()
        self.state.return_value = ('en0','192.0.2.3')
        with self.assertRaises(backend.CoreError):
            self.call('status')
        self.assertFalse(self.start.exists())
        self.assertFalse(self.core.running)

    def test_lease_core_crash(self):
        self.start_tun()
        os.kill(self.core.pid, 9)
        self.net.agent.wait(timeout=5)
        self.assertFalse(self.start.exists())
        with self.assertRaises(backend.CoreError):
            self.call('status')
        self.client.disconnect()

    def test_real_tun_fake_ip_domain_forwarding(self):
        import routing
        from core import reserve
        # Use the exact single-core Fake-IP resolver with a loopback test inlet.
        tcp, udp = reserve(0)
        with tcp, udp:
            bridge_port = tcp.getsockname()[1]
        front = self.stack.enter_context(socket.socket())
        front.bind(('127.0.0.1', 0))
        front.settimeout(3)
        front.listen()
        ordinary = routing.deny_payload(bridge_port)
        ordinary.update(proxies=[dict(name='test', type='http', server='127.0.0.1', port=front.getsockname()[1])],
                        rules=['MATCH,test'], hosts={'server.lan': '192.0.2.45'})
        self.core.tun = network.native_tun(9999, 'utun7', 0, 1400, True, True)
        self.core.tun_dns_servers = ['127.0.0.1']
        plan = self.core.payload(ordinary)
        self.core.tun = None
        tcp, udp = reserve(0)
        with tcp, udp:
            dns_port = tcp.getsockname()[1]
        plan['dns']['listen'] = '127.0.0.1:%d' % dns_port
        plan.update({'tun': {'enable': False}, 'mixed-port': bridge_port, 'bind-address': '127.0.0.1'})
        file = self.root / 'fake-dns.json'
        file.write_text(json.dumps(plan))
        # Enable the IPv6 pool only in this isolated no-utun child, even
        # when the physical network has no IPv6 addresses.
        child = subprocess.Popen([self.core.binary, '-d', self.root, '-f', file], cwd=self.root,
                                 env={'HOME': str(self.root), 'SKIP_SYSTEM_IPV6_CHECK': 'true'})
        self.stack.callback(child.wait, timeout=5)
        self.stack.callback(child.terminate)
        for _ in range(50):
            if not subprocess.call([self.core.socket_tool, str(child.pid), str(dns_port), '0']):
                break
            time.sleep(.02)
        else:
            self.fail('DNS listener did not start')
        def lookup(domain, qtype):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                client.settimeout(3)
                name = b''.join(bytes([len(s)]) + s.encode() for s in domain.split('.')) + bytes(1)
                req = struct.pack('!6H', 222, 256, 1, 0, 0, 0) + name + struct.pack('!HH', qtype, 1)
                client.sendto(req, ('127.0.0.1', dns_port))
                reply = client.recv(1024)
                self.assertEqual(reply[6:8], b'\x00\x01', (domain,qtype,reply.hex()))
                return reply[-4:] if qtype == 1 else reply[-16:]
        self.assertEqual(lookup('server.lan', 1), socket.inet_aton('192.0.2.45'))
        for qtype, tag, prefix in ((1, 1, '198.18.'), (28, 4, 'fdfe:dcba:9876:')):
            fake = lookup('relayharbor.test', qtype)
            address = socket.inet_ntop(socket.AF_INET if qtype == 1 else socket.AF_INET6, fake)
            self.assertTrue(address.startswith(prefix), address)
            with socket.create_connection(('127.0.0.1', bridge_port), timeout=3) as client:
                client.sendall(b'\x05\x01\x00')
                self.assertEqual(client.recv(2), b'\x05\x00')
                client.sendall(bytes([5, 1, 0, tag]) + fake + struct.pack('!H', 3456))
                self.assertEqual(client.recv(10)[:2], b'\x05\x00')
                client.sendall(b'ping')
                with front.accept()[0] as peer:
                    peer.settimeout(3)
                    request = peer.recv(4096)
                    self.assertIn(b'CONNECT relayharbor.test:3456 ', request)
                    peer.sendall(b'HTTP/1.1 200 OK\r\n\r\n')
                    self.assertEqual(peer.recv(4), b'ping')
                    peer.sendall(b'pong')
                    self.assertEqual(client.recv(4), b'pong')

    def test_native_mixed_port(self):
        import routing
        self.core.start()
        ordinary = routing.deny_payload(self.core.port)
        ordinary.update(ipv6=True, rules=['MATCH,DIRECT'])
        self.core.api.load_config(ordinary, force=True)
        self.core.verify_settings()

        def probe(family, host, udp, reject=False):
            with ExitStack() as scope:
                target = scope.enter_context(socket.socket(family, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM))
                target.bind((host, 0))
                target.settimeout(.6 if reject else 3)
                if not udp:
                    target.listen()
                addr = (b'\x01' if family == socket.AF_INET else b'\x04') + socket.inet_pton(family, host)
                addr += target.getsockname()[1].to_bytes(2, 'big')
                ctrl = scope.enter_context(socket.create_connection(('127.0.0.1', self.core.port), timeout=3))
                stream = scope.enter_context(ctrl.makefile('rb'))
                ctrl.sendall(b'\x05\x01\x00')
                self.assertEqual(stream.read(2), b'\x05\x00')
                ctrl.sendall(b'\x05\x03\x00\x01' + bytes(6) if udp else b'\x05\x01\x00' + addr)
                reply = stream.read(10)
                self.assertEqual(reply[:4], b'\x05\x00\x00\x01')
                if udp:
                    client = scope.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                    client.settimeout(3)
                    client.bind(('127.0.0.1', 0))
                    client.sendto(bytes(3) + addr + b'ping', ('127.0.0.1', int.from_bytes(reply[-2:], 'big')))
                    if reject:
                        with self.assertRaises(socket.timeout):
                            target.recv(512)
                        return
                    body, peer = target.recvfrom(512)
                    self.assertEqual(body, b'ping')
                    target.sendto(b'pong', peer)
                    self.assertTrue(client.recv(512).endswith(b'pong'))
                else:
                    ctrl.sendall(b'ping')
                    if reject:
                        with self.assertRaises(socket.timeout):
                            target.accept()
                        return
                    conn = scope.enter_context(target.accept()[0])
                    conn.settimeout(3)
                    self.assertEqual(conn.recv(4), b'ping')
                    conn.sendall(b'pong')
                    self.assertEqual(stream.read(4), b'pong')

        for family, host in [(socket.AF_INET, '127.0.0.1'), (socket.AF_INET6, '::1')]:
            for udp in (False, True):
                with self.subTest(host=host, udp=udp):
                    probe(family, host, udp)
        self.core.api.load_config(routing.deny_payload(self.core.port), force=True)
        for udp in (False, True):
            probe(socket.AF_INET, '127.0.0.1', udp, reject=True)

    def test_effective_proxy_mismatch_rolls_back(self):
        (self.root / 'override').touch()
        with self.assertRaises(backend.CoreError):
            self.call('connect')
        self.assertEqual(self.snapshot(), self.original)
        self.assertFalse(self.net.journal.exists())

    def test_proxy_lease_abrupt_eof(self):
        self.call('connect')
        process = self.net.agent
        self.net.shutdown()
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.snapshot(), self.original)
        self.assertTrue(self.net.journal.exists())

    def test_proxy_reuse_and_shutdown(self):
        for _ in range(3):
            self.call('connect')
            agent = self.net.agent
            state = self.call('disconnect')
            self.assertFalse(state['networkWarning'] or state['repair'])
            self.assertEqual(self.snapshot(), self.original)
            self.assertIsNone(agent.poll())
            self.original['wifi']['HTTPPort'] += 1
            self.save(self.original)
        self.proxy_launch.assert_called_once()
        self.net.shutdown()
        self.assertEqual(agent.returncode, 0)

    def test_proxy_lock_transient_errors(self):
        # Simulate an edit between synchronize and lock, then contention.
        (self.root / 'lock-status').write_text('3005,3002')
        for _ in range(2):
            self.assertTrue(self.call('connect')['connected'])
            self.assertFalse(self.call('disconnect')['repair'])
            self.assertEqual(self.snapshot(), self.original)
            self.original['wifi']['HTTPPort'] += 1
            self.save(self.original)
        self.proxy_launch.assert_called_once()

    def test_proxy_lock_failures_are_distinct_and_safe(self):
        faults = self.root / 'lock-status'
        for status, message, count in [(3002, '正在被修改', 5), (3005, '连续变化', 5), (1003, '权限', 1)]:
            with self.subTest(status=status):
                faults.write_text(','.join([str(status)] * count))
                with self.assertRaisesRegex(backend.CoreError, message) as failed:
                    self.call('connect')
                self.assertEqual(failed.exception.code, f'proxy.lock.{status}')
                self.assertFalse(self.net.journal.exists())
                self.assertFalse(self.core.running)
                self.assertEqual(self.snapshot(), self.original)
        faults.unlink()
        self.assertTrue(self.call('connect')['connected'])
        self.assertFalse(self.call('disconnect')['repair'])
        self.assertEqual(self.snapshot(), self.original)

    def test_proxy_authorization_denied(self):
        self.proxy_launch.side_effect = lambda *_: subprocess.Popen(['/usr/bin/false'])
        with self.assertRaisesRegex(backend.CoreError, '授权'):
            self.call('connect')
        self.assertFalse(self.core.running)
        self.assertEqual(self.net.mode, 'local')
        self.assertEqual(self.snapshot(), self.original)
        self.assertFalse(self.net.journal.exists())

    def test_proxy_wrong_peer(self):
        with patch.object(network, 'root_peer', return_value=False), self.assertRaises(backend.CoreError):
            self.call('connect')
        self.assertEqual(self.snapshot(), self.original)
        self.assertFalse(self.net.journal.exists())

    def test_invalid_receipt_is_retained(self):
        self.net.journal.write_bytes(b'damaged')
        with self.assertRaises(backend.CoreError):
            self.call('repair')
        self.assertTrue(self.net.status()['repair'])
        invalid = {kind + key: value for kind in ('HTTP', 'HTTPS', 'SOCKS')
                   for key, value in [('Proxy', 'external'), ('Port', 8888), ('Enable', 1)]}
        self.net.journal.write_bytes(plistlib.dumps({'before': {'wifi': {}}, 'after': {'wifi': invalid}}))
        with self.assertRaises(backend.CoreError):
            self.call('repair')
        with self.assertRaises(backend.CoreError):
            self.call('connect')
        self.assertEqual(self.snapshot(), self.original)

    def test_tun_route_loss(self):
        self.start_tun()
        def drift():
            return ('utun9', 'utun7') if self.start.exists() else (None,None)
        with patch.object(network, 'ipv6_routes', side_effect=drift), self.assertRaises(backend.CoreError):
            self.call('status')
        self.assertFalse(self.start.exists())
        self.assertFalse(self.core.running)

    def test_uplink_changed_before_authorization(self):
        self.fake_network()
        self.state.side_effect = [('en0', '192.0.2.2'), ('en1', '192.0.2.2')]
        with self.assertRaises(backend.CoreError):
            self.call('connect', 'tun')
        self.launch.assert_not_called()
        self.assertFalse(self.start.exists())

    def test_foreign_peer_cannot_start_tunnel(self):
        self.fake_network()
        with patch.object(network, 'root_peer', return_value=False), self.assertRaises(backend.CoreError):
            self.call('connect', 'tun')
        self.assertFalse(self.start.exists())
        self.assertFalse(self.core.running)

    def test_unrestored_routes_raise_warning(self):
        self.start_tun()
        with patch.object(network, 'routes', return_value={'utun7'}):
            result = self.call('disconnect')
        self.assertIn('无法确认', result['networkWarning'])
        self.assertFalse(self.start.exists())

    def test_denied_admin(self):
        self.fake_network()
        self.launch.side_effect = lambda *_: subprocess.Popen(['/usr/bin/false'])
        with self.assertRaises(backend.CoreError):
            self.call('connect', 'tun')
        self.assertFalse(self.start.exists())
        self.assertFalse(self.core.running)


if __name__ == '__main__':
    unittest.main()
