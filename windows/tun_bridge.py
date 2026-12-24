"""Session-scoped Windows TUN handoff. No subscription data crosses UAC."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess

import core_host

# Filled only by the Windows packaging script.
BRIDGE_SHA = 'BUILD_TUN_SHA'
BRIDGE = Path(__file__).resolve().with_name('RelayHarbor.Tun.exe')
STAGES = {11: '初始化授权会话', 12: '请求管理员权限', 13: '等待授权结果',
          20: '检查管理员令牌', 21: '打开会话', 22: '检查其他实例',
          23: '核验调用进程', 24: '核验内核文件', 25: '核验端口归属',
          26: '复核网络出口', 27: '建立进程清理机制', 28: '创建受保护目录',
          29: '准备虚拟网卡配置', 30: '启动虚拟网卡内核', 31: '核验虚拟网卡路由'}


class TunError(Exception):
    pass


def available():
    return os.name == 'nt' and len(BRIDGE_SHA) == 64 and BRIDGE.is_file()


def _verify():
    if not available() or hashlib.sha256(BRIDGE.read_bytes()).hexdigest() != BRIDGE_SHA:
        raise TunError('TUN 组件缺失或校验失败，请使用完整的 Windows 测试包。')


class Bridge:
    def __init__(self):
        self.child = None
        _verify()
        try:
            result = subprocess.run(
                [str(BRIDGE), '--inspect'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise TunError('未找到单一可用的网络出口，或已有 VPN / TUN 在运行。请检查网卡和默认路由。')
            index, name = result.stdout.strip().split(b' ')
            self.index = int(index)
            self.interface = base64.b64decode(name, validate=True).decode('utf-8')
            if self.index <= 0 or not self.interface or len(self.interface) > 256:
                raise ValueError()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise TunError('TUN 网络出口检查失败。') from exc

    @property
    def running(self):
        return self.child is not None and self.child.poll() is None

    def start(self, host):
        _verify()
        if not host.running or host.port < 1024 or core_host._loopback_listener_pid(host.port) != host.pid:
            raise TunError('TUN 需要已核验的本机端口，请使用自动端口或 1024 以上端口。')
        self.child = subprocess.Popen(
            [str(BRIDGE), '--start', str(host.pid), str(host.port), str(self.index)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if self.child.stdout.readline(32).strip() != b'READY' or not self.running:
            code = self.child.wait(timeout=10)
            if code == 5:
                raise TunError('已取消 TUN 授权，未连接。')
            if code == 6:
                raise TunError('TUN 网卡或路由未就绪，已停止接管。')
            raise TunError('TUN 启动失败（{}，代码 {}）。'.format(STAGES.get(code, '启动组件'), code))

    def stop(self):
        child = self.child
        if child is None:
            return
        self.child = None
        try:
            child.stdin.close()
            code = child.wait(timeout=11)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3)
            raise TunError('TUN 清理超时，请检查网卡和路由。') from exc
        finally:
            child.stdout.close()
        if code in (7, 8):
            raise TunError('TUN 运行中断或原路由未恢复，请检查网络状态。')
