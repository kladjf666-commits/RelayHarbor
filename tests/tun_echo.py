"""Native single-core TUN echo fixture. The VM build routes ONLY the two documentation IPs.

Run without arguments for the unprivileged, loopback-only SOCKS check.
--guest uses a separate, VM-specific bridge. Never load a subscription.
"""
from pathlib import Path
import argparse
from contextlib import nullcontext
import ipaddress
import os
import secrets
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading

HOSTS = ('192.0.2.77', '2001:db8::77')
LO = '127.0.0.1'


def exact(stream, n):
    data = stream.read(n)
    if len(data) != n:
        raise EOFError
    return data


class Sink(socketserver.StreamRequestHandler):
    """Reply only to this run's nonce. No outbound connections."""
    def handle(self):
        self.connection.settimeout(5)
        try:
            self.exchange()
        except (OSError, EOFError):
            pass

    def exchange(self):
        r = self.rfile
        ver, size = exact(r, 2)
        if ver != 5 or 0 not in exact(r, size):
            return
        self.wfile.write(b'\x05\x00')
        ver, cmd, _, kind = exact(r, 4)
        if ver != 5 or kind not in (1, 4):
            return
        addr = str(ipaddress.ip_address(exact(r, 4 if kind == 1 else 16)))
        port = int.from_bytes(exact(r, 2), 'big')
        ok = b'\x05\x00\x00\x01\x7f\x00\x00\x01'
        if cmd == 1 and addr in HOSTS and port == 18080:
            self.wfile.write(ok + bytes(2))
            if exact(r, 32) == self.server.nonce:
                self.wfile.write(self.server.nonce)
        elif cmd == 3:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.bind((LO, 0))
                udp.settimeout(.3)
                self.wfile.write(ok + struct.pack('!H', udp.getsockname()[1]))
                while not self.server.done.is_set():
                    try:
                        msg, peer = udp.recvfrom(512)
                    except socket.timeout:
                        continue
                    if peer[0] != LO or msg[:8] != b'\0\0\0\1'+socket.inet_aton(HOSTS[0]):
                        continue
                    port = int.from_bytes(msg[8:10], 'big')
                    if port == 18080 and msg[10:] == self.server.nonce:
                        udp.sendto(msg, peer)
                    elif port == 53 and msg[10:] == self.server.query:
                        udp.sendto(msg[:10]+self.server.answer, peer)


def send_test(server, host, bridge, target, port, datagram):
    header = bytes([1 if target == HOSTS[0] else 4])+ipaddress.ip_address(target).packed+struct.pack('!H', port)
    payload, expected = (server.query, server.answer) if port == 53 else (server.nonce, server.nonce)
    if bridge is not None:
        if not bridge.running or subprocess.run([str(bridge_path), '--probe-route'], timeout=5).returncode:
            raise RuntimeError('测试专用路由未就绪，已取消发送')
        if not datagram:
            with socket.create_connection((target, port), timeout=4) as tcp:
                tcp.sendall(payload)
                with tcp.makefile('rb') as reply:
                    return exact(reply, len(expected)) == expected
        destination = target, port
        prefix = b''
    else:
        destination = LO, host.port
        prefix = bytes(3)+header
    with (nullcontext() if bridge else socket.create_connection((LO, host.port), timeout=4)) as ctrl:
        if bridge is None:
            with ctrl.makefile('rb') as reply:
                ctrl.sendall(b'\5\1\0')
                if exact(reply, 2) != b'\5\0':
                    return False
                if not datagram:
                    ctrl.sendall(b'\5\1\0'+header)
                    if exact(reply, 10)[:2] != b'\5\0':
                        return False
                    ctrl.sendall(payload)
                    return exact(reply, len(expected)) == expected
                ctrl.sendall(b'\5\3\0\1'+bytes(6))
                if exact(reply, 10) != b'\5\0\0\1'+socket.inet_aton(LO)+struct.pack('!H',host.port):
                    return False
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.settimeout(4)
            udp.connect(destination)
            udp.send(prefix+payload)
            return udp.recv(512) == prefix+expected


def run(package, guest, preflight=False, interface=None, results=None):
    global bridge_path
    sys.path.insert(0, str(package))
    import core_api
    import core_host
    import standalone
    import tun_bridge
    bridge = None
    if results is None:
        results = []
    if guest or preflight:
        tun_bridge._verify()
        kit = Path(__file__).resolve().parent
        bridge_path = package/'RelayHarbor.TestTun.exe'
        tun_bridge.BRIDGE = bridge_path
        tun_bridge.BRIDGE_SHA = (kit/'bridge.sha256').read_text(encoding='ascii').strip().lower()
        tun_bridge._verify()
        config = subprocess.check_output([str(bridge_path), '--policy'], timeout=4)
        if b"route-address: [192.0.2.77/32, '2001:db8::77/128']" not in config or b'0.0.0.0/1' in config:
            raise RuntimeError('测试网段不匹配')
        results.append('组件校验和测试地址  OK')
        if guest:
            tun_bridge.STAGES[41] = '当前虚拟机与测试包不匹配'
            bridge = tun_bridge.Bridge()
            results.append('原网卡检查  OK')

    with tempfile.TemporaryDirectory() as tmp, socketserver.ThreadingTCPServer((LO, 0), Sink) as echo:
        echo.daemon_threads = True
        echo.done = threading.Event()
        echo.nonce = secrets.token_hex(16).encode('ascii')
        echo.query = secrets.token_bytes(2)+b'\1\0\0\1'+bytes(6)+b'\x20'+echo.nonce+b'\7invalid\0\0\1\0\1'
        echo.answer = echo.query[:2]+b'\x81\x83'+echo.query[4:]
        threading.Thread(target=echo.serve_forever, daemon=True).start()
        host = core_host.CoreHost(package/'mihomo/mihomo-windows-amd64-v1.exe',
            standalone.CORE_SHA256, standalone.CORE_VERSION, work_root=tmp)
        try:
            if bridge:
                results.append("请求单核授权")
                host.tun_launcher = tun_bridge.Supervisor()
                results.append("权限助手就绪  OK")
            host.start()
            active_pid = host.pid
            api = core_api.CoreAPI(host)
            if bridge or interface:
                host.tun_uplink = bridge.interface if bridge else interface
            payload = {'mode':'rule','allow-lan':False,'bind-address':LO,'mixed-port':host.port,
                'ipv6':True,'dns':{'enable':False},'tun':{'enable':False},'geo-auto-update':False,
                'proxies':[dict(name='LocalEcho',type='socks5',server=LO,port=echo.server_address[1],udp=True)],
                'rules':['IP-CIDR,192.0.2.77/32,LocalEcho,no-resolve',
                         'IP-CIDR6,2001:db8::77/128,LocalEcho,no-resolve','MATCH,REJECT']}
            if bridge:
                available = host.tun_launcher.geo_files
                results.append("已核验分流库  " + (", ".join(sorted(available)) or "无"))
                if 'Country.mmdb' in available:
                    # Exercise the private -d directory on load and reload. Both
                    # target IPs still match the echo rules first. No remote URL.
                    payload['rules'].insert(-1, 'GEOIP,CN,REJECT,no-resolve')
                    payload['geox-url'] = {'mmdb':'http://127.0.0.1:1/Country.mmdb'}
            api.load_config(payload)
            if bridge and 'Country.mmdb' in available:
                if not any(str(row.get('type','')).lower() == 'geoip' for row in api.rules()):
                    raise RuntimeError("GeoIP 规则回读失败")
                results.append("主内核加载 GeoIP 规则  OK")
            tun_bridge._check_owner(host)
            if bridge:
                results.append(f"控制与代理端口同属 Mihomo PID {active_pid}  OK")
                try:
                    bridge.start(host)
                except core_api.ControllerError:
                    try:
                        current = api.configs().get("tun", {})
                        for field in ("enable", "device", "stack", "mtu", "auto-route",
                                      "auto-detect-interface", "dns-mode", "dns-hijack", "route-address"):
                            results.append(f"{field} = {current.get(field)!s}"[:120])
                    except core_api.ControllerError:
                        results.append("无法读取网卡状态")
                    raise
                results.append("原生 TUN 和专用路由  OK")
                api.load_config(payload)
                tun_bridge._check_owner(host)
                if host.pid != active_pid or not api.configs()['tun']['enable']:
                    raise RuntimeError('策略重载未保留同一内核或网卡')
                results.append("策略重载同一 PID  OK")
            for label,ip,port,udp in [('TCP IPv4',0,18080,False),('TCP IPv6',1,18080,False),
                                      ('UDP IPv4',0,18080,True),('DNS UDP',0,53,True)]:
                try:
                    ok = send_test(echo, host, bridge, HOSTS[ip],port,udp)
                    results.append(label+('  OK' if ok else '  FAIL'))
                except (OSError, EOFError) as exc:
                    results.append(label+'  FAIL '+type(exc).__name__)
            if bridge:
                if bridge.stop():
                    raise RuntimeError("第一次关闭出现异常")
                if host.pid != active_pid or api.configs()['tun']['enable']:
                    raise RuntimeError("关闭 TUN 时内核或路由异常")
                results.append("第一次关闭并恢复路由  OK")
                bridge = tun_bridge.Bridge()
                bridge.start(host)
                tun_bridge._check_owner(host)
                if host.pid != active_pid or not send_test(echo, host, bridge, HOSTS[0], 18080, False):
                    raise RuntimeError("复用主内核重新开启失败")
                results.append(f"关闭再开仍为 PID {host.pid}  OK")
        finally:
            try:
                if bridge:
                    started = bridge.ready
                    interruption = bridge.stop()
                    if interruption:
                        results.append("FAIL " + interruption)
                    elif started:
                        results.append('路由恢复  OK')
            finally:
                host.stop()
                if getattr(host, 'tun_launcher', None):
                    host.tun_launcher.close()
                echo.done.set()
                echo.shutdown()
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--guest', action='store_true')
    mode.add_argument('--preflight', action='store_true', help='Check both binaries and test policy without starting TUN')
    parser.add_argument('--interface', help='Exercise interface binding in the local echo test')
    args = parser.parse_args()
    if args.guest:
        import ctypes
        kit = Path(__file__).resolve().parent
        rows = []
        try:
            run(kit.parent, True, results=rows)
        except Exception as exc:
            rows.append('FAIL '+type(exc).__name__+' '+str(exc)[:250])
        report = '\n'.join(rows)
        try:
            (Path(tempfile.gettempdir())/'RelayHarbor-tun-check.txt').write_text(report,encoding='utf8')
        finally:
            ctypes.windll.user32.MessageBoxW(0,report,'RelayHarbor · 单核 TUN 验收',0x10 if 'FAIL' in report else 0x40)
    else:
        package = (Path(__file__).resolve().parent.parent if args.preflight
                   else Path(os.environ['RH_STANDALONE_PACKAGE']).resolve())
        rows = run(package, False, args.preflight, args.interface)
        print('\n'.join(rows))
        sys.exit(int(any('FAIL' in row for row in rows)))
