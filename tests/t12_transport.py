"""Test the isolated sink and real core on loopback. Never start TUN here."""
from pathlib import Path
import ipaddress
import socket
import struct
import subprocess
import sys
import tempfile
import time
import hashlib

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'build' / 'RelayHarbor-T12-Lab'


def read(sock, size):
    data = bytearray()
    while len(data) < size:
        more = sock.recv(size-len(data))
        if not more:
            raise EOFError
        data.extend(more)
    return bytes(data)


def endpoint(host, port):
    ip = ipaddress.ip_address(host)
    return bytes([1 if ip.version == 4 else 4]) + ip.packed + struct.pack('!H', port)


def open_socks(port, cmd, addr):
    s = socket.create_connection(('127.0.0.1', port), timeout=2)
    try:
        s.sendall(b'\x05\x01\x00')
        assert read(s, 2) == b'\x05\x00'
        s.sendall(bytes([5, cmd, 0])+addr)
        reply = read(s, 4)
        assert reply[:3] == b'\x05\x00\x00'
        read(s, 4 if reply[3] == 1 else 16)
        return s, struct.unpack('!H', read(s, 2))[0]
    except BaseException:
        s.close()
        raise


def exercise(port, nonce):
    for host in ['192.0.2.77', '2001:db8::77']:
        channel, _ = open_socks(port, 1, endpoint(host, 18080))
        with channel:
            channel.sendall(nonce)
            assert read(channel, len(nonce)) == nonce
            print('TCP OK', host)
    channel, relay = open_socks(port, 3, endpoint('0.0.0.0', 0))
    with channel, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.settimeout(3)
        udp.connect(('127.0.0.1', relay))
        query = bytes.fromhex('12340100000100000000000020') + nonce + b'\x07invalid\x00\x00\x01\x00\x01'
        for dest, data in [(18080, nonce), (53, query)]:
            prefix = b'\x00'*3+endpoint('192.0.2.77', dest)
            udp.send(prefix+data)
            received = udp.recv(512)
            want = data if dest == 18080 else data[:2]+b'\x81\x83'+data[4:]
            assert received == prefix+want
            print('UDP OK', dest)
    try:
        channel, _ = open_socks(port, 1, endpoint('192.0.2.77', 18081))
        with channel:
            channel.sendall(nonce)
            assert channel.recv(32) == b''
    except (ConnectionError, EOFError):
        pass


def run():
    core = LAB / 'mihomo-windows-amd64-v1.exe'
    assert hashlib.sha256(core.read_bytes()).hexdigest() == '91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292'
    policy = subprocess.check_output([str(LAB / 'RelayHarbor.TunLab.exe'), '--show-policy'], text=True)
    with tempfile.TemporaryDirectory() as folder:
        sink = subprocess.Popen([sys.argv[1], '--loopback-sink'], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            dest, nonce = sink.stdout.readline().split()
            with socket.socket() as local:
                local.bind(('127.0.0.1', 0))
                port = local.getsockname()[1]
            policy = (policy.split('tun:\n')[0] + 'tun: {enable: false}\n' +
                      f'socks-port: {port}\nbind-address: 127.0.0.1\nproxies:\n' +
                      policy.split('\nproxies:\n')[1].replace('port: 23000', 'port: '+dest.decode('ascii')))
            assert 'enable: true' not in policy and 'auto-route' not in policy
            path = Path(folder) / 'config.yaml'
            path.write_text(policy, encoding='ascii')
            app = subprocess.Popen([str(core), '-d', folder, '-f', str(path)], cwd=folder,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(1)
                assert app.poll() is None
                exercise(port, nonce)
            finally:
                app.terminate()
                app.wait(5)
        finally:
            out, _ = sink.communicate(b'\n', timeout=8)
            print(out.decode('ascii').strip())
        assert sink.returncode == 0


if __name__ == '__main__':
    run()
