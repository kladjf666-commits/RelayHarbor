"""Session-scoped macOS network changes. Test-key sessions never request system permissions."""
import base64
import json
import plistlib
import stat
import ctypes
import ipaddress
import struct
import os
from pathlib import Path
import re
import select
import shlex
import socket
import subprocess
import tempfile
import time

from core import CoreError, native_tun, reserve

HERE = Path(__file__).resolve().parent
PROXY_SHA = '@PROXY_SHA@'
LEASE_SHA = '@LEASE_SHA@'
CORE_SHA = '@CORE_SHA@'
PATH = '/usr/bin:/bin:/usr/sbin:/sbin'
ENV = {'PATH': PATH, 'LC_ALL': 'C'}
QUIET = dict(env=ENV, stderr=subprocess.DEVNULL)
DESTINATIONS = ('1.0.0.1', '65.0.0.1', '129.0.0.1', '193.0.0.1')


def read(*args, cwd=None):
    try:
        return subprocess.check_output(args, timeout=3, cwd=cwd, text=True, **QUIET)
    except (OSError, subprocess.SubprocessError):
        raise CoreError('无法核验系统网络状态。') from None


def route(destination):
    family = '-inet6' if ':' in destination else '-inet'
    version = 'IPv6' if family == '-inet6' else 'IPv4'
    try:
        result = subprocess.run(['/sbin/route', '-n', 'get', family, destination],
                                capture_output=True, text=True, timeout=3, env=ENV)
    except (OSError, subprocess.SubprocessError):
        raise CoreError(f'无法读取 {version} 路由。') from None
    # Darwin route(8) can report ESRCH on stderr and still exit successfully.
    diagnostic = result.stderr.strip()
    if not result.stdout.strip() and diagnostic in (
            'route: writing to routing socket: not in table', 'route: not in table'):
        if family == '-inet6':
            return None
        raise CoreError('未找到 IPv4 出口。')
    if result.returncode or diagnostic:
        raise CoreError(f'无法读取 {version} 路由。')
    name = re.search(r'^[ \t]*interface:[ \t]*(\w+)[ \t]*$', result.stdout, re.M)
    if not name:
        raise CoreError(f'无法识别 {version} 路由的网络接口。')
    return name[1]


def interfaces():
    return set(read('/sbin/ifconfig', '-l').split())


def network_state():
    if re.search(r'\((?:Connected|Connecting|Disconnecting)\)', read('/usr/sbin/scutil', '--nc', 'list')):
        raise CoreError('请先断开其他 VPN。')
    if re.search(r'\b\w+Enable\s*:\s*1\b', read('/usr/sbin/scutil', '--proxy')):
        raise CoreError('检测到系统代理，请先解除接管。')
    uplink = route('default')
    if not re.fullmatch('en[0-9]+', uplink):
        raise CoreError('TUN 需要独立的以太网或 Wi-Fi 出口。')
    address = read('/usr/sbin/ipconfig', 'getifaddr', uplink).strip()
    if not address:
        raise CoreError('无法确认物理接口地址。')
    return uplink, address


def routes():
    return {route(ip) for ip in DESTINATIONS}


def ipv6_routes():
    return tuple(route(ip) for ip in ('2001:db8::1', '9000::1'))


def system_dns():
    # Capture numeric upstreams before the temporary TUN resolver exists.
    servers = []
    for raw in re.findall(r'^\s*nameserver\[\d+\]\s*:\s*(\S+)', read('/usr/sbin/scutil', '--dns'), re.M):
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_loopback:
            continue
        if raw not in servers:
            servers.append(raw)
    return servers


def tun_dns_active():
    return '198.18.0.2' in system_dns()


def device_name(fd):
    # SYSPROTO_CONTROL / UTUN_OPT_IFNAME, as used by Mihomo on Darwin.
    with socket.fromfd(fd, 32, socket.SOCK_DGRAM, 2) as dev:
        return dev.getsockopt(2, 2, 32).rstrip(b'\0').decode('ascii')


class LeaseRejected(CoreError):
    """The helper declined the request and is ready for another mode."""


def receive_device(channel, before):
    line, ancillary, flags, _ = channel.recvmsg(64, socket.CMSG_SPACE(4))
    fds = [fd for level, kind, data in ancillary
           if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS)
           for fd, in struct.iter_unpack('i', data)]
    try:
        while line and not line.endswith(b'\n') and len(line) < 64:
            more = channel.recv(64 - len(line))
            if not more:
                break
            line += more
        if line.startswith(b'TUN_FAILED '):
            messages = {b'ROUTE': '写入 TUN 路由失败。', b'DNS': '注册 TUN 临时 DNS 失败。',
                        b'INTERFACE': 'macOS 未能配置 utun 虚拟网卡。',
                        b'FD': 'macOS 未能传递虚拟网卡。'}
            raise LeaseRejected(messages.get(line[11:].strip(), '无法启动 TUN 助手。'))
        if (flags & socket.MSG_CTRUNC or len(fds) != 1 or fds[0] < 3 or
                not re.fullmatch(rb'DEVICE utun[0-9]{1,6}\n', line)):
            raise CoreError('未收到完整的虚拟网卡。')
        name = line.split()[1].decode('ascii')
        os.set_inheritable(fds[0], False)
        if name in before or device_name(fds[0]) != name:
            raise CoreError('虚拟网卡已被占用或与系统回读不符。')
        return name, fds.pop()
    finally:
        for fd in fds:
            os.close(fd)


def privileged_command(core, channel):
    # Both modes share a single authenticated session. Only a TUN build
    # stages sing-tun. The authenticated core always runs as the user.
    binaries = [('system-proxy', PROXY_SHA)]
    if core is not None:
        if core.digest != CORE_SHA or core.binary != HERE / 'mihomo':
            raise CoreError('接管内核校验失败。')
        binaries.append(('tun-lease', LEASE_SHA))
    command = 'serve-tun' if core is not None else 'serve'
    lines = ['set -eu', 'umask 077', 'export PATH=' + PATH,
             'dir=$(/usr/bin/mktemp -d /private/var/run/relayharbor.XXXXXXXX)',
             'cd "$dir"', """trap 'cd / && /bin/rm -rf -- "$dir"' EXIT"""]
    for name, digest in binaries:
        if not re.fullmatch('[a-f0-9]{64}', digest):
            raise CoreError('接管组件校验信息缺失。')
        lines += [f'/bin/cat < {shlex.quote(str(HERE / name))} > {name}',
                  f'actual=$(/usr/bin/shasum -a 256 {name})',
                  f'[ "${{actual%% *}}" = "{digest}" ]', f'/bin/chmod 700 {name}']
    lines += [f'/usr/bin/env -i HOME="$dir" TMPDIR="$dir" PATH={PATH} ./system-proxy {command} '
              f'{shlex.quote(channel)} {os.getpid()} {os.getuid()} </dev/null >/dev/null 2>&1']
    return '\n'.join(lines)


LABEL = 'io.relayharbor.standalone.network'
SERVICE_SOCKET = '/private/var/run/' + LABEL + '.sock'
SERVICE_DIR = Path('/Library/PrivilegedHelperTools') / LABEL
SERVICE_PLIST = Path('/Library/LaunchDaemons') / (LABEL + '.plist')


def service_definition():
    app = HERE.parents[1]
    result = subprocess.run(['/usr/bin/codesign', '-dvvv', app], capture_output=True, text=True,
                            env=ENV, timeout=5)
    match = re.search(r'^CDHash=([0-9a-f]{40})$', result.stderr, re.M)
    if result.returncode or not match or os.getuid() == 0:
        raise CoreError('无法核验 RelayHarbor 应用签名。')
    return dict(Label=LABEL, AssociatedBundleIdentifiers=['io.relayharbor.standalone'],
                ProgramArguments=[str(SERVICE_DIR / 'system-proxy'), 'daemon',
                                  str(os.getuid()), match[1]],
                WorkingDirectory=str(SERVICE_DIR), ProcessType='Background',
                Sockets=dict(Control=dict(SockPathName=SERVICE_SOCKET, SockPathMode=0o666)))


def installed(definition):
    try:
        return (SERVICE_PLIST.lstat().st_uid == 0 and not SERVICE_PLIST.is_symlink() and
                plistlib.loads(SERVICE_PLIST.read_bytes()) == definition)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def wait_for_socket():
    # launchctl bootstrap can return before launchd renames the socket.
    for _ in range(50):
        try:
            info = os.lstat(SERVICE_SOCKET)
            if stat.S_ISSOCK(info.st_mode) and info.st_uid == 0:
                return
            break
        except FileNotFoundError:
            time.sleep(.1)
    raise CoreError('网络助手未启动，请在系统设置的登录项与扩展中允许 RelayHarbor 在后台运行。')


def installation_command(definition):
    # No paths, proxy settings or shell fragments from the backend protocol.
    # Stage and verify both executables in a private, root-owned directory.
    encoded = base64.b64encode(plistlib.dumps(definition)).decode('ascii')
    lines = ['set -eu', 'umask 077', 'export PATH=' + PATH,
             f'target={SERVICE_DIR}', f'plist={SERVICE_PLIST}',
             'stage=$(/usr/bin/mktemp -d /Library/PrivilegedHelperTools/.relayharbor.XXXXXXXX)',
             """trap '/bin/rm -rf -- "$stage"' EXIT""",
             '[ ! -L "$target" ] && [ ! -L "$plist" ] || exit 1',
             '[ ! -e "$target/lease.plist" ] || exit 1']
    for name, digest in [('system-proxy', PROXY_SHA), ('tun-lease', LEASE_SHA)]:
        if not re.fullmatch('[a-f0-9]{64}', digest):
            raise CoreError('接管组件校验信息缺失。')
        lines += [f'/bin/cat < {shlex.quote(str(HERE / name))} > "$stage/{name}"',
                  f'actual=$(/usr/bin/shasum -a 256 "$stage/{name}")',
                  f'[ "${{actual%% *}}" = "{digest}" ]',
                  f'/bin/chmod 700 "$stage/{name}"']
    lines += [f"echo {encoded} | /usr/bin/base64 -D > \"$stage/service.plist\"",
              '/usr/bin/plutil -lint "$stage/service.plist" >/dev/null',
              '/bin/chmod 644 "$stage/service.plist"',
              f'if /bin/launchctl print system/{LABEL} >/dev/null 2>&1; then /bin/launchctl bootout system/{LABEL}; fi',
              '[ ! -e "$target" ] || /bin/mv "$target" "$stage/previous"',
              '[ ! -e "$plist" ] || /bin/mv "$plist" "$stage/previous.plist"',
              'if /bin/mkdir -m 700 "$target" && /bin/mv "$stage/system-proxy" "$stage/tun-lease" "$target/" &&',
              '   /bin/mv "$stage/service.plist" "$plist" && /bin/launchctl bootstrap system "$plist"; then exit 0; fi',
              '/bin/rm -f "$plist" "$target/system-proxy" "$target/tun-lease"',
              '/bin/rmdir "$target" || true',
              '[ ! -d "$stage/previous" ] || /bin/mv "$stage/previous" "$target"',
              'if [ -f "$stage/previous.plist" ]; then /bin/mv "$stage/previous.plist" "$plist"; /bin/launchctl bootstrap system "$plist"; fi',
              'exit 1']
    return '\n'.join(lines)


class ServiceSession:
    """The authenticated socket is the lease. No persistent GUI scripting process."""
    def __init__(self, token):
        self.channel = None
        self.deadline = time.monotonic() + 10
        print(json.dumps({'networkHelper': token}), flush=True)

    def poll(self):
        if self.channel is None:
            return 1 if time.monotonic() >= self.deadline else None
        if self.channel.fileno() < 0:
            return 1
        return 1 if select.select([self.channel], [], [], 0)[0] else None


def authorize_proxy(channel, core):
    if core is None:
        return subprocess.Popen(['/usr/bin/osascript', '-e', 'on run argv',
                                 '-e', 'do shell script (item 1 of argv) with administrator privileges',
                                 '-e', 'end run', privileged_command(None, channel)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, **QUIET)
    match = re.fullmatch(r'/tmp/tmp([a-z0-9_]{8})/control', channel)
    if not match or core.digest != CORE_SHA or core.binary != HERE / 'mihomo':
        raise CoreError('接管内核或控制通道校验失败。')
    definition = service_definition()
    if not installed(definition):
        if subprocess.call(['/usr/bin/codesign', '--verify', '--strict', HERE.parents[1]], **QUIET):
            raise CoreError('应用文件验证失败，未安装助手。')
        try:
            subprocess.run(['/usr/bin/osascript', '-e', 'on run argv',
                            '-e', 'do shell script (item 1 of argv) with administrator privileges '
                            'with prompt "RelayHarbor 需要安装或更新系统代理与 TUN 网络助手。"',
                            '-e', 'end run', installation_command(definition)], timeout=120,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True, **QUIET)
        except subprocess.SubprocessError:
            raise CoreError('网络助手安装已取消或失败。请检查系统设置中的后台项目。') from None
        if not installed(definition):
            raise CoreError('网络助手未就绪，请检查系统设置中的后台项目。')
    wait_for_socket()
    return ServiceSession(match[1])


def root_peer(sock):
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    return (ctypes.CDLL(None).getpeereid(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0
            and uid.value == 0)


class Network:
    def __init__(self, core, cancel, *, enabled=False, tun_enabled=False):
        self.core = core
        self.cancel = cancel
        self.enabled = enabled
        self.tun_enabled = tun_enabled
        self.helper = HERE / 'system-proxy'
        self.journal = core.root / 'system-proxy.plist'
        self.pending = self.mode = 'local'
        self.agent = None
        self.tun_started = False
        self.attach = None
        self.before_takeover = None
        self.proxy_agent = self.proxy_socket = self.proxy_reader = None
        self.tunnel = None
        self.tun_ipv6 = False
        self.warning = ''

    def status(self):
        return dict(networkAvailable=self.enabled, takeover=self.mode, pending=self.pending,
                    repair=self.mode != 'system' and self.journal.exists(), networkWarning=self.warning,
                    tunIPv6=self.tun_ipv6, tunDNS=bool(self.tunnel and self.core.tun_dns_servers),
                    helperReady=bool(self.proxy_agent and self.proxy_agent.poll() is None))

    def validate(self, mode, protected, *, stack=0, mtu=1400, dns=False):
        if mode == 'local':
            return
        if not self.enabled or mode not in ('system', 'tun'):
            raise CoreError('此构建未开放网络接管。')
        if self.mode != 'system' and self.journal.exists():
            raise CoreError('请先修复上次系统代理。')
        if mode == 'tun':
            if not self.tun_enabled:
                raise CoreError('此构建未开放 TUN。')
            if type(stack) is not int or stack not in (0, 1, 2) or type(mtu) is not int or not 1280 <= mtu <= 1500 or type(dns) is not bool:
                raise CoreError('请检查 TUN 协议栈、MTU 和 DNS 设置。')
            if protected:
                raise CoreError('TUN 无法核验应用归属，请先移除应用分流和 Firefox 绑定。')

    def prepare(self, mode, protected, *, stack=0, mtu=1400, dns=False):
        self.validate(mode, protected, stack=stack, mtu=mtu, dns=dns)
        if mode == 'local':
            return
        if mode == 'tun':
            self.stack, self.mtu = stack, mtu
            self.baseline = network_state()
            self.v6 = ipv6_routes()
            if routes() != {self.baseline[0]} or self.v6 not in ((None, None), (self.baseline[0],) * 2):
                raise CoreError('检测到其他隧道或分流路由。')
            self.servers = None
            if dns:
                servers = system_dns()
                if not servers or '198.18.0.2' in servers or 'fdfe:dcba:9876::2' in servers:
                    raise CoreError('无法确定原网络 DNS，请检查 DNS 或关闭 TUN 的 DNS 接管。')
                self.servers = servers
            self.before = interfaces()
        elif not int(read(str(self.helper), 'inspect', cwd=self.core.root)):
            raise CoreError('没有可接管的网络服务。')
        self.pending = mode
        self.warning = ''

    def _wait(self, fd, deadline):
        while time.monotonic() < deadline and not self.cancel.is_set():
            if select.select([fd], [], [], .15)[0]:
                return
            if self.agent.poll() is not None:
                break
        raise CoreError('授权已取消或接管未完成。')

    def shutdown(self):
        # EOF is also the helper's rollback signal if the backend dies.
        if self.proxy_reader:
            self.proxy_reader.close()
        if self.proxy_socket:
            try:
                self.proxy_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.proxy_socket.close()
        if self.proxy_agent and not isinstance(self.proxy_agent, ServiceSession):
            try:
                self.proxy_agent.wait(timeout=4)
            except subprocess.TimeoutExpired:
                # A system dialog may still be open. Its private listener is gone.
                pass
        self.proxy_agent = self.proxy_socket = self.proxy_reader = None

    def _open_helper(self, *, starting=False):
        try:
            if (not self.proxy_agent or self.proxy_agent.poll() is not None or
                    select.select([self.proxy_socket], [], [], 0)[0]):
                self.shutdown()
                with tempfile.TemporaryDirectory(prefix='tmp', dir='/tmp') as folder, socket.socket(socket.AF_UNIX) as server:
                    path = folder + '/control'
                    server.bind(path)
                    server.listen(1)
                    self.agent = self.proxy_agent = authorize_proxy(path, self.core if self.tun_enabled else None)
                    self._wait(server, time.monotonic() + 120)
                    self.proxy_socket, _ = server.accept()
                    if not root_peer(self.proxy_socket):
                        raise CoreError('无法核验网络助手。')
                    if isinstance(self.proxy_agent, ServiceSession):
                        self.proxy_agent.channel = self.proxy_socket
                    self.proxy_socket.settimeout(7)
                    self.proxy_reader = self.proxy_socket.makefile('rb')
            self.agent = self.proxy_agent
            if self.cancel.is_set() or (not starting and not self.core.owns(self.core.port)):
                raise CoreError('接管已取消或本机端口归属发生变化。')
        except Exception:
            self.shutdown()
            self.agent = None
            raise

    def _system(self, port):
        self._open_helper()
        try:
            if self.before_takeover:
                self.before_takeover()
            self.proxy_socket.sendall(port.to_bytes(2, 'big'))
            line = self.proxy_reader.readline(1 << 20)
            if not line.startswith(b'PLAN ') or not line.endswith(b'\n'):
                match = re.fullmatch(rb'PREFS (-?[0-9]{1,10})\n', line)
                if match:
                    status = int(match[1])
                    message = {3002: '系统网络设置正在被修改，请稍后重试。',
                               3005: '系统网络设置连续变化，请稍后重试。',
                               1003: 'macOS 拒绝了网络助手修改网络设置的权限。'}
                    error = CoreError(message.get(status, f'无法锁定系统网络设置（错误 {status}）。'))
                    error.code = f'proxy.lock.{status}'
                    raise error
                if not line:
                    error = CoreError('网络助手在返回接管方案前断开了连接。')
                    error.code = 'proxy.closed'
                    raise error
                raise CoreError({b'PAC\n': '检测到 PAC 或自动发现，未接管。', b'EMPTY\n': '没有可接管的网络服务。'}
                                .get(line, '系统代理助手未返回有效的接管方案。'))
            receipt = base64.b64decode(line[5:-1], validate=True)
            with open(self.journal, 'xb', opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
                output.write(receipt)
                output.flush()
                os.fsync(output.fileno())
            if self.cancel.is_set():
                raise CoreError('接管已取消。')
            self.proxy_socket.sendall(b'\x01')
            reply = self.proxy_reader.readline(32)
            if reply == b'ROLLED_BACK\n':
                self.journal.unlink()
            if reply != b'READY\n':
                raise CoreError('系统代理未生效，请检查恢复状态。')
        except Exception:
            self.shutdown()
            self.agent = None
            raise

    def _original_routes(self):
        return routes() == {self.baseline[0]} and ipv6_routes() == self.v6

    def _tunnel_routes(self):
        actual = routes()
        if len(actual) != 1:
            return None
        name = next(iter(actual))
        if name in self.before or not re.fullmatch('utun[0-9]+', name):
            return None
        v6 = ipv6_routes()
        if v6 == (name, name):
            return name, True
        # Never downgrade a previously verified dual-stack connection.
        if not self.tun_ipv6 and v6 == self.v6 == (None, None):
            return name, False
        return None

    def _tun(self, port, starting):
        if network_state() != self.baseline or not self._original_routes():
            raise CoreError('出口已改变，请重新连接。')
        self._open_helper(starting=starting)
        if network_state() != self.baseline or not self._original_routes():
            raise CoreError('授权期间网络已改变。')
        dns = bool(self.servers)
        if dns and system_dns() != self.servers:
            raise CoreError('DNS 出口已改变。')
        if self.cancel.is_set():
            raise CoreError('接管已取消。')
        ipv6 = self.v6 != (None, None)
        if self.before_takeover:
            self.before_takeover()
        self.proxy_socket.sendall(struct.pack('!HHB', 0, self.mtu, dns | (ipv6 << 1)))
        try:
            self.tunnel, fd = receive_device(self.proxy_socket, self.before)
        except LeaseRejected:
            raise
        except Exception:
            self.shutdown()
            raise
        self.tun_started = True
        try:
            self.core.tun_dns_servers = self.servers
            self.attach(port, native_tun(fd, self.tunnel, self.stack, self.mtu, ipv6, dns))
        finally:
            os.close(fd)
        deadline = time.monotonic() + 10
        routes_ready = False
        while time.monotonic() < deadline and not self.cancel.is_set():
            if select.select([self.proxy_socket], [], [], .15)[0]:
                raise CoreError('TUN 助手连接中断。')
            verified = self._tunnel_routes()
            if verified and verified[0] == self.tunnel:
                self.tun_ipv6 = verified[1]
                routes_ready = True
                if not dns or tun_dns_active():
                    return
        if self.cancel.is_set():
            raise CoreError('接管已取消。')
        if routes_ready and dns:
            raise CoreError('未检测到 TUN 临时 DNS，已停止。可关闭 DNS 接管重试。')
        raise CoreError('TUN 路由未通过核验，已请求停止。')

    def confirm(self, mode, port):
        if not self.enabled or mode != self.pending or mode not in ('system', 'tun'):
            raise CoreError('没有待确认的接管请求。')
        starting = mode == 'tun' and self.core.process is None
        if starting:
            if type(port) is not int or not (port == 0 or 1024 <= port <= 65535):
                raise CoreError('端口必须留空或填写 1024–65535。')
            tcp, udp = reserve(port)
            with tcp, udp:
                port = tcp.getsockname()[1]
        elif not self.core.owns(self.core.port):
            raise CoreError('本机端口归属发生变化。')
        elif port != self.core.port:
            result = subprocess.run([self.core.socket_tool, str(os.getpid()), str(port), '0'], timeout=2, **QUIET)
            if result.returncode:
                raise CoreError('应用入口归属无法确认。')
        self.mode, self.pending = mode, 'local'
        try:
            if mode == 'system':
                self._system(port)
            else:
                # Drain any cancelled offline speed test before opening utun.
                with self.core.diagnostic_lock:
                    self._tun(port, starting)
            self.check()
            if self.cancel.is_set() or not self.core.owns(self.core.port):
                raise CoreError('接管已取消或本机端口归属发生变化。')
        except Exception:
            self.close()
            raise

    def check(self):
        if self.mode == 'local':
            return
        if self.agent.poll() is not None:
            raise CoreError('接管助手已退出。')
        if self.mode == 'tun':
            if select.select([self.proxy_socket], [], [], 0)[0]:
                raise CoreError('TUN 助手连接中断。')
            if network_state() != self.baseline:
                raise CoreError('TUN 出口或路由已改变，已停止接管。')
            verified = self._tunnel_routes()
            if not verified or verified[0] != self.tunnel:
                raise CoreError('TUN 路由已改变，已停止接管。')
            self.tun_ipv6 = verified[1]
            if self.core.tun_dns_servers and not tun_dns_active():
                raise CoreError('TUN DNS 已改变，已停止接管。')
        elif read(str(self.helper), 'verify', str(self.journal), cwd=self.core.root).strip() != 'OK':
            raise CoreError('系统代理已发生变化，已停止接管并保留外部修改。')

    def repair(self):
        if not self.enabled or self.mode != 'local' or not self.journal.exists():
            raise CoreError('没有可执行的系统代理修复。')
        if subprocess.call([self.helper, 'repair'], cwd=self.core.root, **QUIET):
            raise CoreError('部分网络服务无法恢复，已保留记录。')
        self.warning = ''

    def close(self):
        mode = self.mode
        self.pending = self.mode = 'local'
        dns = self.core.tun_dns_servers
        self.core.tun_dns_servers = None
        if self.core.tun:
            self.core.stop()
        agent, self.agent = self.agent, None
        if not agent or (mode == 'tun' and not self.tun_started):
            return
        self.tun_started = False
        try:
            self.proxy_socket.sendall(b'\x00')
            reply = self.proxy_reader.readline(64)
            if reply != (b'STOPPED\n' if mode == 'tun' else b'RESTORED\n'):
                raise OSError
            if mode == 'system':
                self.journal.unlink()
        except (OSError, ValueError, AttributeError):
            self.shutdown()
            if mode == 'system':
                self.warning = '无法确认系统代理已恢复，请检查网络设置并修复。'
        if mode != 'tun':
            return
        try:
            for _ in range(15):
                if (self._original_routes() and (not self.tunnel or self.tunnel not in interfaces())
                        and (not dns or not tun_dns_active())):
                    break
                time.sleep(.2)
            else:
                raise CoreError('route')
        except (CoreError, OSError, subprocess.TimeoutExpired):
            self.warning = '无法确认网络恢复，请检查 DNS 和默认路由。'
        finally:
            self.tunnel = None
            self.tun_ipv6 = False
