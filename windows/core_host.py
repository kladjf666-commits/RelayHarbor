"""Own one verified Mihomo process with a loopback-only authenticated control port."""
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from dataclasses import dataclass

CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_SO_EXCLUSIVEADDRUSE = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)


class CoreError(RuntimeError):
    code = 'core'

    def __init__(self, message='', **info):
        super().__init__(message)
        self.info = info


class CoreUnsupported(CoreError):
    code = 'unsupported'


class CoreMissing(CoreError):
    code = 'missing'


class CoreHashMismatch(CoreError):
    code = 'hash'


class CoreArchitectureMismatch(CoreError):
    code = 'architecture'


class CoreVersionMismatch(CoreError):
    code = 'version'


class CoreVerifyError(CoreError):
    code = 'verify'


class CoreAlreadyRunning(CoreError):
    code = 'already_running'


class CoreLaunchError(CoreError):
    code = 'launch'


class PortInUse(CoreError):
    code = 'port_in_use'


class StartTimeout(CoreError):
    code = 'start_timeout'


class CoreExited(CoreError):
    code = 'exited'

    def __init__(self, returncode, message=None, **info):
        self.returncode = returncode
        if message is None:
            message = '内核在启动阶段退出（退出码 {}）。'.format(returncode)
        super().__init__(message, returncode=returncode, **info)


class StopTimeout(CoreError):
    code = 'stop_timeout'


class CoreNotRunning(CoreError):
    code = 'not_running'


class CleanupError(CoreError):
    code = 'cleanup'


class JobObjectError(CoreError):
    code = 'job'


@dataclass(frozen=True)
class BinaryInfo:
    path: Path
    sha256: str
    version: str
    architecture: str


if os.name == 'nt':
    _KERNEL32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _get_tcp_table = ctypes.WinDLL('iphlpapi').GetExtendedTcpTable
    _get_tcp_table.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_int,
        ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    _get_tcp_table.restype = ctypes.c_uint32

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
            'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ('PerProcessUserTimeLimit', ctypes.c_int64),
            ('PerJobUserTimeLimit', ctypes.c_int64),
            ('LimitFlags', ctypes.c_uint32),
            ('MinimumWorkingSetSize', ctypes.c_size_t),
            ('MaximumWorkingSetSize', ctypes.c_size_t),
            ('ActiveProcessLimit', ctypes.c_uint32),
            ('Affinity', ctypes.c_size_t),
            ('PriorityClass', ctypes.c_uint32),
            ('SchedulingClass', ctypes.c_uint32),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ('BasicLimitInformation', _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ('IoInfo', _IO_COUNTERS),
            ('ProcessMemoryLimit', ctypes.c_size_t),
            ('JobMemoryLimit', ctypes.c_size_t),
            ('PeakProcessMemoryUsed', ctypes.c_size_t),
            ('PeakJobMemoryUsed', ctypes.c_size_t),
        ]

    _KERNEL32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _KERNEL32.CreateJobObjectW.restype = ctypes.c_void_p
    _KERNEL32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    _KERNEL32.SetInformationJobObject.restype = ctypes.c_int
    _KERNEL32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _KERNEL32.AssignProcessToJobObject.restype = ctypes.c_int
    _KERNEL32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _KERNEL32.TerminateJobObject.restype = ctypes.c_int
    _KERNEL32.CloseHandle.argtypes = [ctypes.c_void_p]
    _KERNEL32.CloseHandle.restype = ctypes.c_int
else:
    _KERNEL32 = None
    _IO_COUNTERS = None
    _JOBOBJECT_BASIC_LIMIT_INFORMATION = None
    _JOBOBJECT_EXTENDED_LIMIT_INFORMATION = None


def _creationflags():
    return CREATE_NO_WINDOW if os.name == 'nt' else 0


def _sha256(path):
    digest = hashlib.sha256()
    try:
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
    except OSError as exc:
        raise CoreVerifyError('无法读取内核文件。') from exc
    return digest.hexdigest().lower()


def _architecture(path):
    try:
        with path.open('rb') as handle:
            dos = handle.read(0x40)
            if len(dos) < 0x40 or dos[:2] != b'MZ':
                raise CoreArchitectureMismatch('内核不是 Windows 可执行文件。')
            offset = struct.unpack_from('<I', dos, 0x3c)[0]
            handle.seek(offset)
            header = handle.read(6)
        if len(header) < 6 or header[:4] != b'PE\0\0':
            raise CoreArchitectureMismatch('内核不是 Windows 可执行文件。')
        machine = struct.unpack_from('<H', header, 4)[0]
    except CoreArchitectureMismatch:
        raise
    except (OSError, struct.error) as exc:
        raise CoreArchitectureMismatch('无法读取内核架构。') from exc
    if machine != 0x8664:
        raise CoreArchitectureMismatch(
            '内核不是 x64 可执行文件（machine=0x{:04x}）。'.format(machine))
    return 'amd64'


def _version_text(path, timeout):
    try:
        result = subprocess.run(
            [str(path), '-v'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=timeout, creationflags=_creationflags())
    except subprocess.TimeoutExpired as exc:
        raise CoreVerifyError('内核版本查询超时。') from exc
    except OSError as exc:
        raise CoreVerifyError('无法执行内核以校验版本。') from exc
    text = result.stdout.decode('utf-8', 'replace').strip()
    if result.returncode != 0:
        raise CoreVerifyError('内核版本查询失败（退出码 {}）。'.format(result.returncode),
                              returncode=result.returncode)
    if not text:
        raise CoreVerifyError('内核版本输出为空。')
    return text.splitlines()[0]


def verify_binary(core_path, expected_sha256, expected_version, timeout=5.0):
    """Verify an explicit absolute executable: SHA-256, x64 PE and reported version."""
    path = Path(core_path)
    if not path.is_absolute():
        raise CoreError('内核路径必须是绝对路径，禁止从 PATH 猜测。')
    if not path.is_file():
        raise CoreMissing('内核文件不存在。', path=str(path))
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
        raise CoreVerifyError('期望的 SHA-256 必须是 64 位十六进制字符串。')
    digest = _sha256(path)
    if not secrets.compare_digest(digest, expected_sha256.lower()):
        raise CoreHashMismatch('内核 SHA-256 不匹配。', expected=expected_sha256.lower(),
                               actual=digest)
    architecture = _architecture(path)
    if not isinstance(expected_version, str) or not expected_version.strip():
        raise CoreVerifyError('必须提供期望的内核版本。')
    version = _version_text(path, timeout)
    wanted = expected_version.strip().lower()
    if wanted.startswith('v'):
        wanted = wanted[1:]
    if not re.search(r'(?<![0-9A-Za-z.])v?' + re.escape(wanted) + r'(?![0-9A-Za-z.])',
                     version, re.IGNORECASE):
        raise CoreVersionMismatch('内核版本不匹配。', expected=expected_version, actual=version)
    return BinaryInfo(path.resolve(), digest, version, architecture)


def minimal_config(port, control_port=None, secret=None):
    """Minimal deny configuration. The optional controller is loopback-only."""
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('port must be an integer between 1 and 65535')
    if (control_port is None) != (secret is None):
        raise ValueError('control_port and secret must be provided together')
    lines = [
        'mode: rule\n',
        'mixed-port: {}\n'.format(port),
        'bind-address: 127.0.0.1\n',
        'allow-lan: false\n',
        'ipv6: false\n',
    ]
    if control_port is not None:
        if (isinstance(control_port, bool) or not isinstance(control_port, int)
                or not 1 <= control_port <= 65535):
            raise ValueError('control_port must be an integer between 1 and 65535')
        if not isinstance(secret, str) or not secret:
            raise ValueError('secret must be a non-empty string')
        lines.extend([
            'external-controller: 127.0.0.1:{}\n'.format(control_port),
            'secret: {}\n'.format(json.dumps(secret)),
        ])
    lines.extend([
        'geo-auto-update: false\n',
        'log-level: warning\n',
        'dns:\n',
        '  enable: false\n',
        'tun:\n',
        '  enable: false\n',
        'profile:\n',
        '  store-selected: false\n',
        '  store-fake-ip: false\n',
        'rules:\n',
        '  - MATCH,REJECT\n',
    ])
    return ''.join(lines)


def _new_job():
    if os.name != 'nt' or _KERNEL32 is None:
        raise CoreUnsupported('进程 Job Object 仅支持 Windows。')
    handle = _KERNEL32.CreateJobObjectW(None, None)
    if not handle:
        raise JobObjectError('无法创建 Job Object。', winerror=ctypes.get_last_error())
    information = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    information.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not _KERNEL32.SetInformationJobObject(
            handle, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(information), ctypes.sizeof(information)):
        error = ctypes.get_last_error()
        _KERNEL32.CloseHandle(handle)
        raise JobObjectError('无法设置 Job Object 生命周期。', winerror=error)
    return int(handle)


def _assign_job(job, process):
    try:
        process_handle = int(process._handle)
    except (AttributeError, TypeError, ValueError) as exc:
        raise JobObjectError('无法取得内核进程句柄。') from exc
    if not _KERNEL32.AssignProcessToJobObject(
            ctypes.c_void_p(job), ctypes.c_void_p(process_handle)):
        raise JobObjectError('无法将内核进程加入 Job Object。',
                             winerror=ctypes.get_last_error())


def _terminate_job(job):
    if job and os.name == 'nt' and _KERNEL32 is not None:
        return bool(_KERNEL32.TerminateJobObject(ctypes.c_void_p(job), 1))
    return False


def _close_handle(handle):
    if handle and os.name == 'nt' and _KERNEL32 is not None:
        _KERNEL32.CloseHandle(ctypes.c_void_p(handle))


def _restrict_directory(directory):
    if os.name != 'nt':
        return
    username = os.environ.get('USERNAME', '')
    domain = os.environ.get('USERDOMAIN', '')
    if not username:
        raise CoreLaunchError('无法确定当前 Windows 账户。')
    account = '{}\\{}'.format(domain, username) if domain else username
    icacls = Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32' / 'icacls.exe'
    if not icacls.is_file():
        raise CoreLaunchError('无法限制临时目录访问权限。')
    try:
        result = subprocess.run(
            [str(icacls), str(directory), '/inheritance:r', '/grant:r',
             account + ':(OI)(CI)F'], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
            creationflags=_creationflags())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CoreLaunchError('无法限制临时目录访问权限。') from exc
    if result.returncode != 0:
        raise CoreLaunchError('无法限制临时目录访问权限。',
                              returncode=result.returncode)


def _port_free(port):
    _probe_bind(port, socket.SOCK_STREAM)
    _probe_bind(port, socket.SOCK_DGRAM)


def _probe_bind(port, kind):
    sock = socket.socket(socket.AF_INET, kind)
    try:
        if _SO_EXCLUSIVEADDRUSE is not None:
            sock.setsockopt(socket.SOL_SOCKET, _SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', port))
    except OSError as exc:
        raise PortInUse('本机端口被占用。', port=port) from exc
    finally:
        sock.close()


_TCP_TABLE_OWNER_PID_LISTENER = 3
_TCP_TABLE_OWNER_PID_CONNECTIONS = 4
_TCP_ESTABLISHED = 5
_LOOPBACK_V4 = socket.inet_aton('127.0.0.1')
_ERROR_INSUFFICIENT_BUFFER = 122
# MIB_TCPROW_OWNER_PID: state, local address/port, remote address/port, PID.
# Preserve the address and the first two bytes of each port in network order.
_TCP_ROW = struct.Struct('<I4s2s2x4s2s2xI')


def _tcp_rows(table_class):
    """Read a single Windows IPv4 owner snapshot without opening any sockets."""
    size = ctypes.c_uint32()
    buffer = None
    # The listener table can grow between the sizing and data calls.
    for _ in range(4):
        status = _get_tcp_table(buffer, ctypes.byref(size), False, socket.AF_INET,
                                table_class, 0)
        if status == _ERROR_INSUFFICIENT_BUFFER:
            buffer = ctypes.create_string_buffer(size.value)
            continue
        if status or buffer is None:
            raise CoreLaunchError('无法核验监听端口归属。', winerror=status)
        count, = struct.unpack_from('<I', buffer)
        if 4 + count * _TCP_ROW.size > len(buffer):
            raise CoreLaunchError('系统返回的监听端口表不完整。')
        return _TCP_ROW.iter_unpack(memoryview(buffer)[4:4 + count * _TCP_ROW.size])
    raise CoreLaunchError('系统监听端口表持续变化，无法核验归属。')


def _loopback_listener_pid(port):
    """Return the IPv4 loopback listener's PID, or None while it is unbound."""
    expected_port = struct.pack('!H', port)
    owner = None
    for _, address, local_port, _, _, pid in _tcp_rows(_TCP_TABLE_OWNER_PID_LISTENER):
        if local_port != expected_port:
            continue
        if address == b'\0\0\0\0':
            raise PortInUse('本机端口已被通配地址监听。', port=port)
        if address != _LOOPBACK_V4:
            continue
        if owner is not None or not pid:
            raise PortInUse('无法唯一确认端口归属。', port=port)
        owner = pid
    return owner


def _loopback_connection_pid(sock, port):
    """Find the server side of this exact connection, not just its listener."""
    client, source = sock.getsockname()
    if client != '127.0.0.1' or sock.getpeername() != ('127.0.0.1', port):
        return None
    server_port, client_port = struct.pack('!H', port), struct.pack('!H', source)
    owner = None
    for state, local, lp, remote, rp, pid in _tcp_rows(_TCP_TABLE_OWNER_PID_CONNECTIONS):
        if (state == _TCP_ESTABLISHED and local == remote == _LOOPBACK_V4
                and lp == server_port and rp == client_port):
            if owner is not None or not pid:
                return None
            owner = pid
    return owner


def _handle_value(process):
    if process is None:
        return None
    try:
        return int(process._handle)
    except (AttributeError, TypeError, ValueError):
        return None


class CoreHost:
    """Manage exactly one verified Mihomo process and its Job Object."""

    def __init__(self, core_path, expected_sha256, expected_version, *, work_root,
                 port=0, startup_timeout=8.0, stop_timeout=5.0, verify_timeout=5.0):
        self.core_path = Path(core_path)
        if not self.core_path.is_absolute():
            raise CoreError('内核路径必须是绝对路径，禁止从 PATH 猜测。')
        if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
            raise CoreError('期望的 SHA-256 必须是 64 位十六进制字符串。')
        if not isinstance(expected_version, str) or not expected_version.strip():
            raise CoreError('必须提供期望的内核版本。')
        if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
            raise CoreError('端口必须是 0 到 65535 的整数。')
        work_root = Path(work_root)
        if not work_root.is_absolute():
            raise CoreError('工作目录必须是绝对路径。')
        if not startup_timeout or startup_timeout <= 0 or not stop_timeout or stop_timeout <= 0:
            raise CoreError('超时时间必须大于 0。')
        self.expected_sha256 = expected_sha256.lower()
        self.expected_version = expected_version
        self.work_root = work_root
        self.requested_port = port
        self.startup_timeout = float(startup_timeout)
        self.stop_timeout = float(stop_timeout)
        self.verify_timeout = float(verify_timeout)
        self._proc = None
        self._job = None
        self._directory = None
        self._last_directory = None
        self._config_path = None
        self._port = None
        self._control_port = None
        self._control_secret = None
        self._instance_id = None
        self._last_pid = None
        self._exit_code = None
        self._info = None

    @property
    def running(self):
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self):
        if self._proc is not None and self._proc.poll() is None:
            return self._proc.pid
        return None

    @property
    def last_pid(self):
        return self._last_pid

    @property
    def port(self):
        return self._port

    @property
    def control_port(self):
        return self._control_port

    @property
    def control_secret(self):
        return self._control_secret

    @property
    def instance_id(self):
        return self._instance_id

    @property
    def directory(self):
        if self._directory is not None:
            return str(self._directory)
        return self._last_directory

    @property
    def config_path(self):
        return str(self._config_path) if self._config_path is not None else None

    @property
    def process_handle(self):
        return _handle_value(self._proc) if self._proc is not None else None

    @property
    def job_handle(self):
        return self._job

    @property
    def exit_code(self):
        if self._proc is not None:
            return self._proc.poll()
        return self._exit_code

    @property
    def binary(self):
        return self._info

    def describe(self):
        return {
            'instance_id': self._instance_id,
            'pid': self.pid,
            'last_pid': self._last_pid,
            'process_handle': self.process_handle,
            'job_handle': self._job,
            'port': self._port,
            'control_port': self._control_port,
            'directory': self.directory,
            'config': self.config_path,
            'core': str(self.core_path),
            'sha256': self._info.sha256 if self._info is not None else None,
            'version': self._info.version if self._info is not None else None,
            'architecture': self._info.architecture if self._info is not None else None,
            'running': self.running,
            'exit_code': self.exit_code,
        }

    def start(self):
        if self._proc is not None:
            if self._proc.poll() is None:
                raise CoreAlreadyRunning('本实例已经在运行。')
            self.stop()
        info = verify_binary(self.core_path, self.expected_sha256,
                             self.expected_version, self.verify_timeout)
        self._info = info
        self._exit_code = None
        attempts = 1 if self.requested_port else 3
        for attempt in range(attempts):
            self._instance_id = None
            self._last_pid = None
            self._proc = None
            self._job = None
            self._directory = None
            self._config_path = None
            self._control_port = None
            self._control_secret = None
            try:
                self._launch(info)
                return self
            except (StartTimeout, PortInUse):
                if attempt + 1 >= attempts:
                    raise
                if self._proc is not None and self._proc.poll() is None:
                    raise
        raise CoreError('内核启动失败。')

    def _launch(self, info):
        port = self.requested_port or self._new_port()
        if self.requested_port:
            _port_free(port)
        self._port = port
        self._control_port = self._new_control_port(port)
        self._control_secret = secrets.token_urlsafe(32)
        try:
            self._create_instance()
            self._write_instance('starting')
            launcher = getattr(self, 'tun_launcher', None)
            if launcher is not None:
                # The elevated owner holds its own kill-on-close job. PID and
                # listener checks always refer to Mihomo, not the supervisor.
                self._proc = launcher.spawn(port, self._control_port, self._control_secret)
                self._last_pid = self._proc.pid
            else:
                job = _new_job()
                self._job = job
                log_path = self._directory / 'core.log'
                try:
                    with log_path.open('xb') as log:
                        proc = subprocess.Popen(
                            [str(info.path), '-d', str(self._directory), '-f', str(self._config_path)],
                            cwd=str(self._directory), stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT, creationflags=_creationflags(), close_fds=True)
                except OSError as exc:
                    raise CoreLaunchError('无法启动内核进程。') from exc
                self._proc = proc
                self._last_pid = proc.pid
                try:
                    _assign_job(job, proc)
                except JobObjectError:
                    code = proc.poll()
                    if code is not None:
                        self._exit_code = code
                        raise CoreExited(code, log_tail=self._log_tail())
                    raise
            self._write_instance('starting')
            self._wait_ready(port)
            self._write_instance('running')
        except Exception:
            self._abort_start()
            raise

    def _new_port(self):
        # Windows reserves different UDP and TCP ranges (e.g. with Hyper-V).
        # A mixed listener needs the same port on both transports.
        # Repeated TCP bind(0) can walk a contiguous UDP exclusion for
        # hundreds of attempts. Sample independent dynamic ports on retry.
        for attempt in range(64):
            candidate = 49152 + secrets.randbelow(16384) if attempt else 0
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    if _SO_EXCLUSIVEADDRUSE is not None:
                        sock.setsockopt(socket.SOL_SOCKET, _SO_EXCLUSIVEADDRUSE, 1)
                    sock.bind(('127.0.0.1', candidate))
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EADDRINUSE, 10013, 10048):
                        raise
                    continue
                port = sock.getsockname()[1]
                try:
                    _probe_bind(port, socket.SOCK_DGRAM)
                except PortInUse:
                    continue
                return port
        raise PortInUse('无法分配可同时监听 TCP 和 UDP 的混合端口。')

    def _new_control_port(self, exclude):
        for _ in range(50):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            if port != exclude:
                return port
        raise PortInUse('无法分配隔离的控制端口。')

    def _create_instance(self):
        try:
            self.work_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CoreLaunchError('无法创建工作目录。') from exc
        if not self.work_root.is_dir():
            raise CoreLaunchError('工作目录不可用。')
        instance_id = secrets.token_hex(8)
        try:
            directory = Path(tempfile.mkdtemp(prefix='rh-core-' + instance_id + '-',
                                              dir=str(self.work_root)))
        except OSError as exc:
            raise CoreLaunchError('无法创建实例目录。') from exc
        try:
            _restrict_directory(directory)
            config_path = directory / 'config.yaml'
            with config_path.open('x', encoding='utf-8', newline='\n') as handle:
                handle.write(minimal_config(self._port, control_port=self._control_port,
                                            secret=self._control_secret))
            self._config_path = config_path
            self._directory = directory
            self._instance_id = instance_id
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    def _write_instance(self, phase):
        if self._directory is None:
            return
        data = self.describe()
        data['host_pid'] = os.getpid()
        data['phase'] = phase
        target = self._directory / 'instance.json'
        temporary = self._directory / 'instance.json.tmp'
        try:
            with temporary.open('w', encoding='utf-8', newline='\n') as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write('\n')
            os.replace(str(temporary), str(target))
        except OSError as exc:
            raise CoreLaunchError('无法写入实例记录。') from exc

    def _bind_failed(self):
        text = self._log_tail(2048)
        return (('Start Mixed' in text and 'bind:' in text)
                or 'Only one usage of each socket address' in text
                or 'address already in use' in text)

    def _wait_ready(self, port):
        deadline = time.monotonic() + self.startup_timeout
        while True:
            code = self._proc.poll()
            if code is not None:
                self._exit_code = code
                raise CoreExited(code, log_tail=self._log_tail())
            if self._bind_failed():
                raise PortInUse('内核无法绑定本机端口。', port=port,
                                log_tail=self._log_tail())
            # Never probe an unknown listener. Check both loopback ports by OS
            # ownership before exposing the authenticated controller.
            owner = _loopback_listener_pid(port)
            if owner is not None and owner != self._proc.pid:
                raise PortInUse('本机端口由其他进程监听。', port=port,
                                owner_pid=owner)
            control_owner = _loopback_listener_pid(self._control_port)
            if control_owner is not None and control_owner != self._proc.pid:
                raise PortInUse('控制端口由其他进程监听。', port=self._control_port,
                                owner_pid=control_owner)
            if owner == self._proc.pid and control_owner == self._proc.pid:
                code = self._proc.poll()
                if code is not None:
                    raise CoreExited(code, log_tail=self._log_tail())
                if self._bind_failed():
                    raise PortInUse('内核无法绑定本机端口。', port=port,
                                    log_tail=self._log_tail())
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise StartTimeout('内核启动超时，未监听本机端口。', port=port,
                                   log_tail=self._log_tail())
            time.sleep(min(0.05, remaining))

    def _log_tail(self, limit=400):
        if self._directory is None:
            return ''
        try:
            data = (self._directory / 'core.log').read_bytes()
        except OSError:
            return ''
        return data[-limit:].decode('utf-8', 'replace')

    def _abort_start(self):
        try:
            self._stop_process(self.stop_timeout)
        except Exception:
            pass
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = None
        self._job = None
        self._control_secret = None
        self._remove_directory(suppress=True)

    def poll(self):
        if self._proc is None:
            return self._exit_code
        code = self._proc.poll()
        if code is not None:
            self._exit_code = code
            self._close_job()
        return code

    def wait(self, timeout=None):
        if self._proc is None:
            raise CoreNotRunning('内核进程不存在。')
        code = self._proc.wait(timeout=timeout)
        self._exit_code = code
        self._close_job()
        return code

    def stop(self, timeout=None):
        if timeout is None:
            timeout = self.stop_timeout
        if self._proc is None:
            self._close_job()
            self._control_secret = None
            self._remove_directory()
            return
        self._stop_process(timeout)
        self._proc = None
        self._job = None
        self._control_secret = None
        self._remove_directory()

    def _stop_process(self, timeout):
        proc = self._proc
        if proc is None:
            self._close_job()
            return
        if proc.poll() is None:
            if self._job is not None:
                _terminate_job(self._job)
            else:
                try:
                    proc.terminate()
                except OSError:
                    pass
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired as again:
                    raise StopTimeout('无法终止自有内核进程。', pid=proc.pid) from again
        self._exit_code = proc.poll()
        self._close_job()

    def _close_job(self):
        handle = self._job
        self._job = None
        if handle:
            _close_handle(handle)

    def _remove_directory(self, suppress=False):
        directory = self._directory
        if directory is None:
            return
        if getattr(self, 'timeline', None):
            self.timeline.core(self, final=True)
            self.timeline.emit('mihomo.stop', exitCode=self._exit_code)
        last_error = None
        for attempt in range(20):
            try:
                shutil.rmtree(directory)
                self._last_directory = str(directory)
                self._directory = None
                return
            except FileNotFoundError:
                self._last_directory = str(directory)
                self._directory = None
                return
            except OSError as exc:
                last_error = exc
                time.sleep(0.05 + attempt * 0.01)
        if suppress:
            return
        raise CleanupError('无法清理内核临时目录。', directory=str(directory)) from last_error

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        return False
