"""Minimal child supervisors. Each launch has its own work directory and lease."""
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
if __name__ == '__main__':
    engine = HERE / 'engine'
    sys.path.insert(0, str(engine if engine.is_dir() else HERE.parents[1] / 'windows'))
from core_host import CoreError

VERSION = '1.19.35'
ARCHITECTURES = {'arm64': 0x0100000C, 'x86_64': 0x01000007}


def private_environment(directory):
    return {
        'HOME': str(directory), 'TMPDIR': str(directory),
        'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8',
    }


def verify_core(binary, digest, directory):
    """Run only the verified bundled binary in place. Isolate external test inputs."""
    if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise CoreError('缺少有效的内核 SHA-256。')
    target = Path(binary)
    try:
        if target == HERE / 'mihomo':
            if not target.is_file() or target.is_symlink() or target.stat().st_size > 128 << 20:
                raise CoreError('应用内核文件无效。')
        else:
            target = directory / 'mihomo'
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


XRAY_VERSION = '26.11.9'
DIGESTS = {'arm64': '1b2d5ebe3a4c332203db24b81a052c6d6688a7f80705090f031b7416013ee1b2'}
BINARY = HERE / 'xray'


def verify_binary(path=BINARY):
    if (not path.is_file() or path.is_symlink() or path.stat().st_size > 128 << 20 or
            hashlib.sha256(path.read_bytes()).hexdigest() != DIGESTS.get(os.uname().machine)):
        raise CoreError('缺少已校验的 macOS Xray ' + XRAY_VERSION + '，请检查应用包或选择 Mihomo。')


def supervise_bridge(root):
    # A separate lease survives a backend crash and reaps only its own child.
    with tempfile.TemporaryDirectory(prefix='bridge-', dir=root) as directory:
        verify_binary()
        config = sys.stdin.buffer.readline(65537)
        if not config.endswith(b'\n'):
            return
        with subprocess.Popen([str(BINARY), 'run', '-format', 'json', '-c', 'stdin:'],
                              cwd=directory, env=private_environment(directory),
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            try:
                with child.stdin:
                    child.stdin.write(config)
                print(child.pid, flush=True)
                while child.poll() is None and not select.select([sys.stdin], [], [], 0.1)[0]:
                    pass
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        child.kill()


if __name__ == '__main__':
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == '--bridge':
        supervise_bridge(sys.argv[2])
    elif len(sys.argv) == 5 and sys.argv[1] == '--supervise':
        supervise(*sys.argv[2:])
    else:
        raise SystemExit(2)
