"""Session-scoped Windows TUN handoff. No subscription data crosses UAC."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import re
import socket
import threading

import core_host

# Filled only by the Windows packaging script.
BRIDGE_SHA = 'BUILD_TUN_SHA'
BRIDGE = Path(__file__).resolve().with_name('RelayHarbor.Tun.exe')
STAGES = {11: '初始化授权会话', 12: '请求管理员权限', 13: '等待授权结果',
          20: '检查管理员令牌', 21: '打开会话', 22: '检查其他实例',
          23: '核验调用进程', 24: '核验内核文件', 25: '核验端口归属',
          26: '复核网络出口', 27: '建立进程清理机制', 28: '创建受保护目录',
          29: '准备虚拟网卡配置', 30: '启动虚拟网卡内核', 31: '核验虚拟网卡路由',
          32: 'IPv4 出口不唯一或不可用', 33: '检测到残留的 RelayHarbor 网卡',
          34: '检测到其他 VPN 或虚拟网卡', 35: 'IPv6 出口与 IPv4 不一致或无法核验',
          36: '原网卡、网关或地址已变化', 37: 'IPv4 路由未指向本程序',
          38: 'IPv6 路由未指向本程序', 39: '测试期间默认路由变化', 40: '无法确认网络状态'}
READY_TIMEOUT = 90



class TunError(Exception):
    pass


def available():
    return os.name == 'nt' and len(BRIDGE_SHA) == 64 and BRIDGE.is_file()


def _verify():
    if not available() or hashlib.sha256(BRIDGE.read_bytes()).hexdigest() != BRIDGE_SHA:
        raise TunError('TUN 组件缺失或校验失败，请使用完整的 Windows 安装包。')


def _reason(code):
    if 700 < code < 800:
        return _reason(code - 700)
    if 800 < code < 900:
        return _reason(code - 800) + _reason(8)
    if code == 5:
        return '已取消 TUN 授权。'
    if code == 6:
        return 'TUN 内核在网卡就绪前停止。'
    if code == 7:
        return 'TUN 会话或内核意外退出。'
    if code == 8:
        return 'TUN 已停止，但未确认网卡和原路由恢复。请检查网络设置。'
    return 'TUN：{}（代码 {}）。'.format(STAGES.get(code, '组件异常'), code)


def _check_handoff(host):
    # Exercise both SOCKS handshakes on the verified loopback listener.
    # UDP ASSOCIATE allocates only a local endpoint and sends no datagrams.
    if not host.running or not 1024 <= host.port <= 65535:
        raise TunError('TUN 需要可用的本机端口，请使用自动端口或 1024 以上端口。')
    try:
        if core_host._loopback_listener_pid(host.port) != host.pid:
            raise TunError(_reason(25))
        with socket.create_connection(('127.0.0.1', host.port), timeout=2) as sock:
            if core_host._loopback_connection_pid(sock, host.port) != host.pid:
                raise TunError(_reason(25))
            with sock.makefile('rb') as reader:
                sock.sendall(b'\x05\x01\x00')
                if reader.read(2) != b'\x05\x00':
                    raise TunError('TUN 本机 SOCKS5 握手失败。')
                sock.sendall(b'\x05\x03\x00\x01'+bytes(6))
                expected = b'\x05\x00\x00\x01\x7f\x00\x00\x01'+host.port.to_bytes(2, 'big')
                if reader.read(10) != expected:
                    raise TunError('TUN 本机 UDP 转交端口未通过核验。')
    except (OSError, core_host.CoreError) as exc:
        raise TunError('TUN 本机 SOCKS5 转交检查失败。') from exc


def _await_ready(child, timeout):
    data = []
    done = threading.Event()

    def read():
        try:
            data.append(child.stdout.readline(32))
        except (OSError, ValueError):
            pass
        finally:
            done.set()

    threading.Thread(target=read, daemon=True, name='tun-ready').start()
    if not done.wait(timeout):
        raise TunError('TUN 管理员授权或网卡启动超时。')
    if data and data[0].strip() == b'READY' and child.poll() is None:
        return
    try:
        code = child.wait(timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise TunError('TUN 启动响应异常。') from exc
    raise TunError(_reason(code))


class Bridge:
    def __init__(self):
        self.child = None
        self.ready = False
        _verify()
        try:
            result = subprocess.run(
                [str(BRIDGE), '--inspect'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise TunError(_reason(result.returncode))
            index, name, token = result.stdout.strip().split(b' ')
            self.index = int(index)
            self.interface = base64.b64decode(name, validate=True).decode('utf-8')
            self.token = token.decode('ascii')
            self.dual = self.token.endswith('6')
            if (self.index <= 0 or not self.interface or len(self.interface) > 256
                    or not re.fullmatch(r'[A-F0-9]{64}[46]', self.token)):
                raise ValueError()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise TunError('TUN 网络出口检查失败。') from exc

    @property
    def running(self):
        return self.ready and self.child is not None and self.child.poll() is None

    def start(self, host):
        _verify()
        if self.child is not None:
            raise TunError('TUN 会话仍在运行。')
        _check_handoff(host)
        self.child = subprocess.Popen(
            [str(BRIDGE), '--start', str(host.pid), str(host.port), str(self.index), self.token],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        _await_ready(self.child, READY_TIMEOUT)
        self.ready = True

    def stop(self):
        child, self.child = self.child, None
        was_ready, self.ready = self.ready, False
        if child is None:
            return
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
        if 700 < code < 800:
            return _reason(code) if was_ready else None
        if code == 8 or 800 < code < 900 or (was_ready and code != 0):
            raise TunError(_reason(code))
