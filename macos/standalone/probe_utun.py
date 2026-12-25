"""Opt-in live Darwin test. Only the RFC 5737 192.0.2.0/28 test prefix may use utun."""
import hashlib
import ipaddress
import ssl
import os
import re
from pathlib import Path
import shutil
import socket
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import time

if __name__ != '__main__' or sys.platform != 'darwin' or os.getuid() == 0 or len(sys.argv) != 3 or sys.argv[2] not in ('--check', '--live'):
    raise SystemExit('Usage: /usr/bin/python3 -I -B -S probe_utun.py PATH.app --check|--live')
SRC = Path(__file__).resolve().parent
RES = Path(sys.argv[1]).resolve() / 'Contents/Resources'
sys.path.insert(0, str(RES))
import backend
import network
import routing
sys.path.append(str(SRC))
import fixtures

PREFIX = ipaddress.ip_network('192.0.2.0/28')
IP_BOUND_IF = 25  # Darwin netinet/in.h


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def snapshot():
    defaults = tuple(line.split()[:2] + line.split()[3:4] for line in
                     network.read('/usr/sbin/netstat', '-rn').splitlines() if line.startswith('default '))
    return (defaults, network.routes(), network.ipv6_routes(),
            network.read('/usr/sbin/scutil', '--dns'), network.read('/usr/sbin/scutil', '--proxy'))


def check_idle():
    default = network.route('default')
    for ip in PREFIX:
        # Darwin otherwise interprets the .0 address as a network lookup.
        route = network.read('/sbin/route', '-n', 'get', '-inet', '-host', str(ip))
        require('interface: ' + default in route, 'Test prefix already routed elsewhere')
    table = network.read('/usr/sbin/netstat', '-rn', '-f', 'inet')
    require(not re.search(r'^192\.0\.2[./\s]', table, re.M), 'Test range in use')


def stage(root):
    subprocess.run(['/usr/bin/codesign', '--verify', '--strict', RES.parents[1]], check=True)
    require(network.CORE_SHA == '1242e5816e0a6d07459fe1f26d0c6ded8ed4b464cf120b818b9ef39c55f913c5',
            'Unsupported core')
    shutil.copy2(RES / 'mihomo', root / 'mihomo')
    require(hashlib.sha256((root / 'mihomo').read_bytes()).hexdigest() == network.CORE_SHA,
            'Invalid Mihomo')
    # Compile the route-restricted variant. Never stage the app's full-route helper.
    lease, helper = root / 'tun-lease', root / 'system-proxy'
    subprocess.run(['/bin/bash', SRC / 'tunadapter/build.sh', lease, 'probe'], check=True)
    subprocess.run(['/usr/bin/xcrun', 'swiftc', '-O', '-D', 'FIXTURE',
                    SRC / 'system_proxy.swift', '-o', helper], check=True)
    network.HERE = root
    network.PROXY_SHA = hashlib.sha256(helper.read_bytes()).hexdigest()
    network.LEASE_SHA = hashlib.sha256(lease.read_bytes()).hexdigest()
    require(network.LEASE_SHA != hashlib.sha256((RES / 'tun-lease').read_bytes()).hexdigest(),
            'Full-route binary is not a probe')
    require(subprocess.check_output([lease, '--check'], text=True) == str(PREFIX), 'Unsafe test routes')
    print('Verified restricted sing-tun build and Mihomo', flush=True)


def authorize(channel, core):
    # Do not allow sing-tun to run dscacheutil when opening or closing this interface.
    cmd = network.privileged_command(core, channel)
    token = 'PATH=' + network.PATH + ' ./system-proxy serve-tun '
    require(cmd.count(token) == 1, 'Unexpected launcher')
    cmd = cmd.replace(token, 'PATH=/var/empty ./system-proxy serve-tun ')
    return subprocess.Popen(['/usr/bin/osascript', '-e', 'on run argv',
                             '-e', 'with timeout of 90 seconds',
                             '-e', 'do shell script (item 1 of argv) with administrator privileges',
                             '-e', 'end timeout', '-e', 'end run', cmd],
                            stdin=subprocess.DEVNULL, env=network.ENV)


def bind_probe(sock, device, address):
    require(ipaddress.ip_address(address) in PREFIX and network.route(address) == device,
            'Missing test route')
    sock.settimeout(4)
    sock.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, socket.if_nametoindex(device))
    sock.bind(('192.0.2.1', 0))


def lookup(device, label):
    query = struct.pack('!6H', 123, 256, 1, 0, 0, 0) + bytes([len(label)]) + label + b'\x04test\x00\x00\x01\x00\x01'
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        bind_probe(udp, device, '192.0.2.2')
        udp.connect(('192.0.2.2', 53))
        udp.send(query)
        reply = udp.recv(4096)
        require(reply[:2] == query[:2] and reply[6:8] == b'\x00\x01', 'DNS response mismatch')
        address = socket.inet_ntoa(reply[-4:])
        require(ipaddress.ip_address(address) in PREFIX, 'Unexpected fake IP')
        print('UDP DNS via', device, '->', address, flush=True)
        return address


def exchange(device, front):
    address = lookup(device, b'relayharbor')
    with socket.socket() as client:
        bind_probe(client, device, address)
        client.connect((address, 3456))
        nonce = os.urandom(16)
        client.sendall(nonce)
        with front.accept()[0] as peer:
            peer.settimeout(4)
            with peer.makefile('rb') as stream:
                require(stream.readline(1024).startswith(b'CONNECT relayharbor.test:3456 '), 'Wrong target')
                while stream.readline(1024) not in (b'', b'\r\n'):
                    pass
                peer.sendall(b'HTTP/1.1 200 OK\r\n\r\n')
                require(stream.read(16) == nonce, 'TCP request mismatch')
                peer.sendall(nonce[::-1])
                require(client.recv(16, socket.MSG_WAITALL) == nonce[::-1], 'TCP reply mismatch')
    print('TCP via the single core and private HTTP test node passed', flush=True)


def restored(before, devices):
    for _ in range(30):
        if network.interfaces() == devices and snapshot() == before:
            check_idle()
            print('Interface removed, test routes cleared, default routes, DNS and proxy unchanged', flush=True)
            return
        time.sleep(.1)
    raise RuntimeError('Network state differs from initial snapshot')


def test_delays(core, plan, dns):
    dns.queries.clear()
    core.api.load_config(plan, force=True)
    for node in ('node1', 'node2'):
        core.api.delay(node, 'http://127.0.0.1:12345/delay', 3000)
    require({'node1.test', 'node2.test'}.issubset(dns.queries), 'Unexpected node resolver')
    print('Both domain nodes passed Mihomo delay checks', flush=True)


class ResidentialFront(fixtures.DelayFront):
    def do_CONNECT(self):
        if self.path != f'home.test:{self.server.page.server_port}':
            return self.send_error(403)
        self.send_response(200)
        self.end_headers()
        fixtures.relay_page(self.connection, self.server)


def residential(device, home, trust):
    accepted = home.accepted
    address = lookup(device, b'page')
    with socket.socket() as client:
        bind_probe(client, device, address)
        client.connect((address, 443))
        with trust.wrap_socket(client, server_hostname='page.test') as tls:
            tls.sendall(b'GET / HTTP/1.0\r\nHost: page.test\r\n\r\n')
            with tls.makefile('rb') as stream:
                require(stream.read().endswith(b'PAGE'), 'Wrong HTTPS payload')
    require(home.accepted == accepted + 1, 'Residential route not used')
    print('TLS via utun, HTTP front and authenticated SOCKS5 home passed', flush=True)


def run(root, front, dns, test_node, residential_node, home):
    stage(root)
    check_idle()
    core = backend.Core(root, root / 'mihomo', network.CORE_SHA, RES / 'check-socket')
    net = network.Network(core, threading.Event(), enabled=True, tun_enabled=True)
    core.fake_range = '192.0.2.1/28'
    upstream = ['127.0.0.1:%d' % dns.server_address[1]]
    core.tun_dns_servers = upstream
    trust = ssl.create_default_context(cafile=str(root / 'ca.pem'))
    front.bind(('127.0.0.1', 0))
    front.listen()
    front.settimeout(4)
    core.start()
    try:
        port = core.port
        plan = routing.deny_payload(port)
        plan.update(proxies=[dict(name='local-test', type='http', server='front.test', port=front.getsockname()[1]),
                             dict(name='pre', type='http', server='front.test', port=residential_node.server_port),
                             dict(name='home', type='socks5', server='home.test', port=home.server_port,
                                  username='fixture', password='dummy', **{'dialer-proxy': 'pre'}),
                             *[dict(name=name, type='http', server=name + '.test', port=test_node.server_port)
                               for name in ('node1', 'node2')]],
                    dns={'enable': False, 'nameserver': ['rcode://refused']},
                    rules=['DOMAIN,page.test,home', 'MATCH,local-test'])
        test_delays(core, plan, dns)
        if sys.argv[2] == '--check':
            return
        launcher = None
        def launch(channel, owner):
            nonlocal launcher
            launcher = authorize(channel, owner)
            return launcher
        network.authorize_proxy = launch
        try:
            net._open_helper()
        except Exception:
            if launcher and launcher.poll() is None:
                launcher.terminate()
                launcher.wait(timeout=5)
            raise
        check_idle()
        before, devices = snapshot(), network.interfaces()
        try:
            for stack, name in enumerate(('gvisor', 'mixed', 'system')):
                net.proxy_socket.sendall(struct.pack('!HHB', 0, 1400, 0))
                device, fd = network.receive_device(net.proxy_socket, devices)
                try:
                    require(network.interfaces() - devices == {device}, 'Interface mismatch')
                    print(name, device, 'created', flush=True)
                    require(snapshot() == before, 'Unrelated network state changed')
                    core.stop()
                    core.start(port, tun=network.native_tun(fd, device, stack, 1400, False, True))
                finally:
                    os.close(fd)
                test_delays(core, plan, dns)
                core.verify_settings()
                exchange(device, front)
                residential(device, home, trust)
                core.stop()
                net.proxy_socket.sendall(b'\x00')
                require(net.proxy_reader.readline(64) == b'STOPPED\n', 'Shutdown failed')
                restored(before, devices)
        finally:
            core.stop()
            net.shutdown()
            restored(before, devices)
    finally:
        net.shutdown()
        core.stop()


with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp, socket.socket() as front, \
        socketserver.UDPServer(('127.0.0.1', 0), fixtures.NodeDNS) as dns, \
        fixtures.local_server(fixtures.WebPage, fixtures.certificate(Path(tmp))) as page, \
        fixtures.local_server(fixtures.AuthSOCKS) as home, \
        fixtures.local_server(ResidentialFront) as residential_node, \
        fixtures.local_server(fixtures.DelayFront) as test_node:
    home.page, residential_node.page = page, home
    dns.queries = []
    threading.Thread(target=dns.serve_forever, daemon=True).start()
    try:
        run(Path(tmp), front, dns, test_node, residential_node, home)
    finally:
        dns.shutdown()
