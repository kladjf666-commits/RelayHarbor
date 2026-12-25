"""macOS process ownership and Mihomo session lifecycle."""

import hashlib
import http.client
import json
import os
import re
import secrets
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import config_model
import core_api
import routing
import subscriptions
from core_host import CoreError

HERE = Path(__file__).resolve().parent
LOOPBACK = '127.0.0.1'
VERSION = '1.19.35'
ARCHITECTURES = {'arm64': 0x0100000C, 'x86_64': 0x01000007}


def private_environment(directory):
    return {
        'HOME': str(directory), 'TMPDIR': str(directory),
        'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
    }


def verify_core(binary, digest, directory):
    """Verify the actual private copy before executing it."""
    if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise CoreError('缺少有效的内核 SHA-256。')
    target = directory / 'mihomo'
    try:
        shutil.copyfile(binary, target)
        target.chmod(0o700)
        with target.open('rb') as source:
            header = source.read(8)
            source.seek(0)
            checksum = hashlib.sha256()
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                checksum.update(chunk)
    except OSError:
        raise CoreError('内核文件不可读取。') from None
    if checksum.hexdigest() != digest:
        raise CoreError('内核 SHA-256 不匹配。')
    if (len(header) != 8 or struct.unpack('<II', header) !=
            (0xFEEDFACF, ARCHITECTURES.get(os.uname().machine))):
        raise CoreError('需要与本机架构一致的 macOS Mihomo 可执行文件。')
    try:
        result = subprocess.run([str(target), '-v'], cwd=directory, timeout=4, check=True,
                                capture_output=True, env=private_environment(directory))
    except (OSError, subprocess.SubprocessError):
        raise CoreError('无法读取内核版本。') from None
    version_line = result.stdout.decode('utf-8', 'replace').splitlines()
    architecture = {'arm64': 'arm64', 'x86_64': 'amd64'}[os.uname().machine]
    if not version_line or not re.fullmatch(
            r'Mihomo(?: Meta)? v' + re.escape(VERSION) + ' darwin ' + architecture + r'(?: .*)?',
            version_line[0]):
        raise CoreError('需要 Mihomo v' + VERSION + ' 的 macOS 发行版。')
    return target


def supervise(binary, digest, root):
    """The lease is held by the backend. EOF also stops the child after a crash."""
    try:
        with tempfile.TemporaryDirectory(prefix='core-', dir=root) as name:
            directory = Path(name)
            plan = json.loads(sys.stdin.buffer.readline(8192))
            lease_fd = plan.pop('_lease', None)
            binary = verify_core(binary, digest, directory)
            configuration = directory / 'config.yaml'
            configuration.write_text(json.dumps(plan), encoding='utf-8')
            configuration.chmod(0o600)
            fd = plan['tun'].get('file-descriptor')
            env = private_environment(directory)
            if fd:
                # Only the lease owner manages the system DNS cache.
                env['PATH'] = '/var/empty'
            with subprocess.Popen([str(binary), '-d', name, '-f', str(configuration)],
                                  cwd=directory, env=env, pass_fds=(fd,) if fd else (),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL) as child:
                if fd:
                    os.close(fd)
                try:
                    print(json.dumps({'pid': child.pid, 'directory': name}), flush=True)
                    # Only the supervisor, never Mihomo, inherits the lease
                    # control socket. Detect loss in either direction without UI polling.
                    inputs = [sys.stdin] if lease_fd is None else [sys.stdin, lease_fd]
                    while child.poll() is None:
                        if select.select(inputs, [], [], 0.05)[0]:
                            break
                    else:
                        if lease_fd is not None:
                            with socket.socket(fileno=lease_fd) as lease:
                                lease.shutdown(socket.SHUT_RDWR)
                finally:
                    if child.poll() is None:
                        child.terminate()
                        try:
                            child.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            child.kill()
                            child.wait()
    except CoreError as exc:
        print(json.dumps({'error': str(exc)}), flush=True)
    except (OSError, ValueError):
        print(json.dumps({'error': '无法启动独立内核。'}), flush=True)


def reserve(port):
    tcp = socket.socket()
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if port:
            # Match Go's TCP listener when reusing a port with TIME_WAIT clients.
            # Never allow SO_REUSEPORT or share a UDP listener.
            tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp.bind((LOOPBACK, port))
        tcp.listen(1)
        udp.bind(tcp.getsockname())
    except OSError:
        tcp.close()
        udp.close()
        raise CoreError('本机端口已被占用。') from None
    return tcp, udp


def native_tun(fd, device, stack, mtu, ipv6, dns):
    # sing-tun owns the routes and resolver. Mihomo owns packet processing
    # and uses its Darwin interface monitor for every outbound dial.
    if fd < 3 or not re.fullmatch('utun[0-9]+', device):
        raise CoreError('无效的虚拟网卡。')
    return {'enable': True, 'file-descriptor': fd, 'device': device,
            'stack': ('gvisor', 'mixed', 'system')[stack], 'mtu': mtu,
            'auto-route': False, 'auto-detect-interface': True,
            'dns-mode': 'disabled', 'dns-hijack': ['any:53'] if dns else [],
            'recvmsgx': False, 'sendmsgx': False,
            'inet6-address': ['fdfe:dcba:9876::1/126'] if ipv6 else []}


class DarwinAPI(core_api.CoreAPI):
    def load_config(self, payload, *, force=False):
        if isinstance(payload, dict):
            payload = json.dumps(self.host.payload(payload), ensure_ascii=False, allow_nan=False)
        return super().load_config(payload, force=force)

    def _verify_owner(self, identity):
        if (not self.host.owns(identity['port']) or
                self._key(self._identity()) != self._bound):
            raise core_api.ControllerIdentityError('控制端口不属于自有内核。')

    def _verify_connection(self, identity, sock):
        if (not self.host.owns(identity['port'], sock.getsockname()[1], wait=0.4) or
                self._key(self._identity()) != self._bound):
            self._expire()
            raise core_api.ControllerIdentityError('无法确认控制连接归属，已停止发送。')


class Core:
    expected_version = VERSION

    def __init__(self, root, binary, digest, socket_tool):
        self.root = root
        self.directory = None
        self.geo_directory = HERE / 'geo'
        self.binary = binary
        self.digest = digest
        self.socket_tool = socket_tool
        self.process = None
        self.pid = None
        self.tun_dns_servers = self.tun = None
        self.diagnostic_lock = threading.Lock()
        self.fake_range = '198.18.0.1/16'
        self.port = None
        self.control_port = None
        self.instance_id = None
        self.control_secret = None
        self.api = None

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None and self.pid is not None

    def owns(self, port, peer=0, *, wait=0):
        deadline = time.monotonic() + wait
        while self.running:
            result = subprocess.run([str(self.socket_tool), str(self.pid), str(port), str(peer)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=1)
            if result.returncode == 0:
                return self.running
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        return False

    def payload(self, payload):
        # The initial deny policy, preflight, commit and rollback must all use
        # the identical Tun configuration. Recreating it closes the inherited fd.
        if self.tun:
            payload = dict(payload, tun=self.tun, ipv6=bool(self.tun['inet6-address']))
            payload.pop('interface-name', None)
        if self.tun_dns_servers:
            original = payload.get('dns') or {}
            # A disabled subscription resolver can still contain stale servers,
            # policies and filters. Do not activate any of them when enabling TUN.
            dns = dict(original) if original.get('enable') else {}
            upstream = self.tun_dns_servers
            def expand(values):
                values = [values] if isinstance(values, str) else values
                return [addr for value in values for addr in
                        (upstream if value in ('system', 'dhcp://system') or
                         value.startswith('system://') else [value])]

            for field in ('nameserver', 'default-nameserver', 'proxy-server-nameserver',
                          'fallback', 'direct-nameserver'):
                if dns.get(field):
                    dns[field] = expand(dns[field])
            if dns.get('nameserver-policy'):
                dns['nameserver-policy'] = {key: expand(values) for key, values in dns['nameserver-policy'].items()}
            for field in ('nameserver', 'default-nameserver'):
                if not dns.get(field):
                    dns[field] = upstream
            if not original.get('enable'):
                dns['proxy-server-nameserver'] = upstream
            dns.update({'enable': True, 'enhanced-mode': 'redir-host'})
            if self.tun:
                dns.update({'enhanced-mode': 'fake-ip', 'fake-ip-range': self.fake_range,
                            'ipv6': payload['ipv6']})
                if payload['ipv6']:
                    dns['fake-ip-range6'] = 'fdfe:dcba:9876::1/64'
                dns.setdefault('fake-ip-filter', ['+.local', '+.lan', 'localhost'])
                if payload.get('rules') == ['MATCH,REJECT'] and not payload.get('unified-delay'):
                    dns['nameserver'] = ['rcode://refused']
            payload = dict(payload, dns=dns)
        elif self.tun:
            payload['dns'] = dict(payload.get('dns') or {}, **{'fake-ip-range': self.fake_range})
            if payload.get('rules') != ['MATCH,REJECT']:
                payload['sniffer'] = {'enable': True, 'parse-pure-ip': True,
                                      'sniff': {'HTTP': {'ports': [80, 8080]},
                                                'TLS': {'ports': [443]}, 'QUIC': {'ports': [443]}}}
        return payload

    def start(self, port=0, *, tun=None, lease=None):
        if self.process is not None:
            raise CoreError('已有正在运行的内核。')
        if type(port) is not int or not (port == 0 or 1024 <= port <= 65535):
            raise CoreError('端口必须留空或填写 1024–65535。')
        if not self.binary.is_file():
            raise CoreError('应用内缺少 Mihomo，请按构建说明放入已校验的内核。')
        proxy_tcp, proxy_udp = reserve(port)
        with proxy_tcp, proxy_udp:
            control_tcp, control_udp = reserve(0)
            with control_tcp, control_udp:
                self.port = proxy_tcp.getsockname()[1]
                self.control_port = control_tcp.getsockname()[1]
        self.tun = tun
        self.control_secret = secrets.token_urlsafe(32)
        self.instance_id = secrets.token_hex(16)
        plan = self.payload(routing.deny_payload(self.port))
        inherited = [tun['file-descriptor']] if tun else []
        if tun and lease is not None:
            plan['_lease'] = lease.fileno()
            inherited.append(lease.fileno())
        plan.update({'external-controller': f'{LOOPBACK}:{self.control_port}',
                     'secret': self.control_secret})
        try:
            self.process = subprocess.Popen(
                [sys.executable, '-I', '-B', '-S', str(HERE / 'backend.py'), '--supervise',
                 str(self.binary), self.digest, str(self.root)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                pass_fds=inherited, env=private_environment(self.root))
            self.process.stdin.write(json.dumps(plan).encode() + b'\n')
            self.process.stdin.flush()
            readable, _, _ = select.select([self.process.stdout], [], [], 7)
            if not readable:
                raise CoreError('内核启动超时。')
            child_line = self.process.stdout.readline(8192)
            child = json.loads(child_line) if child_line else {}
            if 'pid' not in child:
                raise CoreError(child.get('error', '内核未启动。'))
            directory = Path(child['directory'])
            if directory.parent != self.root or not directory.name.startswith('core-') or directory.is_symlink():
                raise CoreError('无法核验内核工作目录。')
            self.directory = directory
            self.pid = child['pid']
            deadline = time.monotonic() + 5
            while self.running and time.monotonic() < deadline:
                if self.owns(self.port) and self.owns(self.control_port):
                    break
                time.sleep(0.03)
            else:
                raise CoreError('内核已退出或未取得回环端口。')
            self.api = DarwinAPI(self, timeout=2)
            self.api.version()
            if tun:
                # The mixed port can open before the Darwin TUN stack is ready.
                while self.running and time.monotonic() < deadline:
                    if (self.api.configs().get('tun') or {}).get('enable'):
                        break
                    time.sleep(.05)
            self.verify_settings()
            subscriptions._verify_deny(self.api.rules())
        except (OSError, ValueError, subprocess.SubprocessError):
            self.stop()
            raise CoreError('启动或核验自有内核失败。') from None
        except Exception:
            self.stop()
            raise

    def verify_settings(self):
        current = self.api.configs()
        if self.tun:
            actual = current.get('tun') or {}
            if (current.get('interface-name') or
                    any(actual.get(k) != self.tun[k] for k in
                        ('device', 'file-descriptor', 'auto-detect-interface', 'mtu', 'auto-route'))):
                raise CoreError('Mihomo 未接入指定的虚拟网卡或未开启自动出口。')
        if (current.get('mode') != 'rule' or current.get('mixed-port') != self.port or
                current.get('bind-address') != LOOPBACK or current.get('allow-lan') is not False or
                (current.get('tun') or {}).get('enable') is not bool(self.tun) or not self.owns(self.port)):
            raise CoreError('本机代理监听或内核设置与预期不符。')

    def verify_runtime(self, model, choices=None, policy=None):
        self.verify_settings()
        rules = self.api.rules()
        groups = self.api.groups()
        subscriptions._verify_groups(model, groups, choices)
        if policy is not None:
            policy.verify(model, rules)
            policy.validate_live_chain(model, groups, self.api.proxies())
        else:
            subscriptions._verify_rules(model, rules)
        return groups

    def stop(self):
        process = self.process
        if process is not None:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            # The lease holder reaps the child and deletes its private directory.
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                raise CoreError('等待内核释放资源超时。') from None
            process.stdout.close()
        self.tun = None
        self.directory = None
        self.process = self.pid = self.port = self.control_port = None
        self.instance_id = self.control_secret = self.api = None

    def probe(self, url, expected):
        try:
            target = urlsplit(url)
            valid = (target.scheme == 'http' and target.hostname == LOOPBACK and target.port and
                     target.netloc == f'{LOOPBACK}:{target.port}' and not target.fragment and
                     target.port not in (self.port, self.control_port) and 0 < len(url) <= 2048 and
                     url.isascii() and all(32 < ord(c) < 127 for c in url))
        except (ValueError, AttributeError):
            valid = False
        if not valid or not isinstance(expected, str) or not 1 <= len(expected) <= 256:
            raise CoreError('填写带端口的 http://127.0.0.1 地址及预期响应。')
        if not self.owns(self.port):
            raise CoreError('无法确认代理入口。')
        connection = http.client.HTTPConnection(LOOPBACK, self.port, timeout=2)
        try:
            connection.connect()
            if not self.owns(self.port, connection.sock.getsockname()[1], wait=0.4):
                raise CoreError('本次请求未连接到自有内核。')
            connection.auto_open = False
            connection.request('GET', url, headers={'Connection': 'close'})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise CoreError(f'回环请求失败（HTTP {response.status}）。')
                return response.read(1025) == expected.encode('utf-8')
        except (OSError, http.client.HTTPException):
            raise CoreError('回环请求失败。') from None
        finally:
            connection.close()
