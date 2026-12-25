"""HTTP residential outbound using a local, pinned Darwin Xray copy."""
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time

import xray_home
from core import CoreError, HERE, private_environment

VERSION = '26.11.9'
DIGESTS = {'arm64': '1b2d5ebe3a4c332203db24b81a052c6d6688a7f80705090f031b7416013ee1b2'}
BINARY = HERE / 'xray'


def verify_binary(path=BINARY):
    if (not path.is_file() or path.is_symlink() or path.stat().st_size > 128 << 20 or
            hashlib.sha256(path.read_bytes()).hexdigest() != DIGESTS.get(os.uname().machine)):
        raise CoreError('缺少已校验的 macOS Xray ' + VERSION + '，请检查应用包或选择 Mihomo。')


def supervise(root):
    # A separate lease survives a backend crash and reaps only its own child.
    with tempfile.TemporaryDirectory(prefix='bridge-', dir=root) as directory:
        binary = Path(directory) / 'xray'
        shutil.copyfile(BINARY, binary)
        binary.chmod(0o700)
        verify_binary(binary)
        config = sys.stdin.buffer.readline(65537)
        if not config.endswith(b'\n'):
            return
        with subprocess.Popen([str(binary), 'run', '-format', 'json', '-c', 'stdin:'],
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


class DarwinHome(xray_home.Home):
    def start(self, profile):
        verify_binary()
        self._proc = subprocess.Popen(
            [sys.executable, '-I', '-B', '-S', str(HERE / 'backend.py'), '--bridge', str(self.owner.root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=private_environment(self.owner.root))
        try:
            self._proc.stdin.write(json.dumps(self.config(profile)).encode() + b'\n')
            self._proc.stdin.flush()
            if select.select([self._proc.stdout], [], [], 5)[0]:
                self.pid = int(self._proc.stdout.readline(32))
                deadline = time.monotonic() + 4
                while self.running and time.monotonic() < deadline:
                    if self.owns_ingress():
                        return
                    time.sleep(0.04)
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
        self.stop()
        raise CoreError('Xray 未能启动或监听端口归属不符。')

    def owns_ingress(self):
        return subprocess.run([str(self.owner.socket_tool), str(self.pid), str(self.ingress), '0'],
                              timeout=1).returncode == 0

    def verify(self, mihomo_pid):
        if (not self.running or not self.owns_ingress() or self.owner.pid != mihomo_pid or
                not self.owner.owns(self.upstream, wait=0.4)):
            raise CoreError('无法核实 Xray 与 Mihomo 的本机端口归属。')

    def stop(self):
        process, self._proc = self._proc, None
        if process:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            process.wait(timeout=7)
            process.stdout.close()
