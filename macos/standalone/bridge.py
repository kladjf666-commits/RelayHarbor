"""HTTP residential outbound using a local, pinned Darwin Xray copy."""
import json
import select
import subprocess
import sys
import time

import xray_home
from core import CoreError, HERE, private_environment, socket_owned
from lease import XRAY_VERSION as VERSION, verify_binary


class DarwinHome(xray_home.Home):
    def start(self, profile):
        verify_binary()
        self._proc = subprocess.Popen(
            [sys.executable, '-I', '-B', '-S', str(HERE / 'lease.py'), '--bridge', str(self.owner.root)],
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
        return socket_owned(self.owner.socket_tool, self.pid, self.ingress)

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
