"""Single-core TUN. Only the verified Mihomo and its job owner run elevated."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import re
import time
import core_api
import rh_pyyaml as yaml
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
          38: 'IPv6 路由未指向本程序', 39: '测试期间默认路由变化', 40: '无法确认网络状态',
          42: '校验或写入 TUN 离线分流库失败'}
READY_TIMEOUT = 90



class TunError(Exception):
    pass


def available():
    return os.name == 'nt' and len(BRIDGE_SHA) == 64 and BRIDGE.is_file()


def _verify():
    if not available() or hashlib.sha256(BRIDGE.read_bytes()).hexdigest() != BRIDGE_SHA:
        raise TunError('TUN 组件缺失或校验失败，请使用完整的 Windows 安装包。')


def _reason(code):
    if code == 5:
        return '已取消 TUN 授权。'
    if code == 6:
        return 'TUN 内核在网卡就绪前停止。'
    if code == 7:
        return 'TUN 会话或内核意外退出。'
    if code == 8:
        return 'TUN 已停止，但未确认网卡和原路由恢复。请检查网络设置。'
    return 'TUN：{}（代码 {}）。'.format(STAGES.get(code, '组件异常'), code)


def _check_owner(host):
    if (not host.running or not host.pid or not 1024 <= host.port <= 65535 or
            core_host._loopback_listener_pid(host.port) != host.pid or
            core_host._loopback_listener_pid(host.control_port) != host.pid):
        raise TunError(_reason(25))


def _response(child, timeout):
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
    if data and data[0].strip() and child.poll() is None:
        line = data[0].strip()
        if re.fullmatch(rb'ERROR [0-9]+', line):
            raise TunError(_reason(int(line[6:])))
        return line
    try:
        code = child.wait(timeout=2)
    except subprocess.TimeoutExpired as exc:
        raise TunError('TUN 启动响应异常。') from exc
    raise TunError(_reason(code))


def _await_ready(child, timeout):
    if _response(child, timeout) != b'READY':
        raise TunError('TUN 启动响应异常。')


class Supervisor:
    """Process facade for CoreHost. No user configuration or paths on the UAC command line."""
    def __init__(self):
        _verify()
        self.pid = None
        self.geo_files = frozenset()
        self.child = subprocess.Popen(
            [str(BRIDGE), '--launch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            _await_ready(self.child, READY_TIMEOUT)
        except Exception:
            self.close()
            raise

    def _write(self, line):
        try:
            self.child.stdin.write(line.encode('ascii')+b'\n')
            self.child.stdin.flush()
        except (OSError, ValueError) as exc:
            raise TunError('TUN 内核管理进程已退出。') from exc

    def spawn(self, port, control, secret):
        if self.pid is not None or not re.fullmatch(r'[A-Za-z0-9_-]{43}', secret):
            raise TunError('TUN 内核启动参数异常。')
        try:
            self._write('{} {} {}'.format(port, control, secret))
            result = _response(self.child, 12)
            match = re.fullmatch(rb'PID ([1-9][0-9]*) ([0-3])', result)
            if not match:
                raise TunError('TUN 内核进程标识异常。')
            self.pid = int(match[1])
            self.geo_files = frozenset(name for bit, name in enumerate(('Country.mmdb', 'geosite.dat'))
                                       if int(match[2]) & (1 << bit))
            return self
        except Exception:
            self.close()
            raise

    def command(self, line, timeout=6):
        self._write(line)
        _await_ready(self.child, timeout)

    def poll(self):
        return self.child.poll()

    def wait(self, timeout=None):
        code = self.child.wait(timeout=timeout)
        self.child.stdout.close()
        return code

    def terminate(self):
        self.child.stdin.close()

    def kill(self):
        self.child.kill()

    def close(self):
        self.terminate()
        try:
            self.wait(timeout=7)
        except subprocess.TimeoutExpired:
            self.kill()
            self.wait(timeout=3)


class Bridge:
    def __init__(self):
        self.host = None
        self.armed = False
        self.ready = False
        _verify()
        try:
            result = subprocess.run(
                [str(BRIDGE), '--inspect'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise TunError(_reason(result.returncode))
            raw = subprocess.check_output([str(BRIDGE), '--policy'], timeout=5,
                                          creationflags=subprocess.CREATE_NO_WINDOW)
            self.policy = yaml.safe_load(raw.decode('ascii'))['tun']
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
        return (self.ready and self.host is not None and self.host.running and
                self.host.pid == self.pid and self.host.tun_launcher.poll() is None)

    def start(self, host):
        _verify()
        _check_owner(host)
        launcher = host.tun_launcher
        if self.host is not None or launcher.pid != host.pid or host.tun_uplink != self.interface:
            raise TunError('TUN 内核身份或出口不一致。')
        self.host, self.pid = host, host.pid
        launcher.command('ARM {} {}'.format(self.index, self.token))
        self.armed = True
        core_api.CoreAPI(host).set_tun(self.policy)
        host.tun_policy = self.policy
        launcher.command('ON', 12)
        _check_owner(host)
        self.ready = True

    def _restored(self):
        for _ in range(8):
            result = subprocess.run([str(BRIDGE), '--restored', str(self.index), self.token],
                                    timeout=3, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode == 0:
                return True
            time.sleep(.3)
        return False

    def stop(self):
        self.ready = False
        host, self.host = self.host, None
        if host is None or not self.armed:
            return
        self.armed = False
        host.tun_policy = None
        try:
            if not host.running or host.pid != self.pid:
                raise TunError(_reason(7))
            host.tun_launcher.command('PAUSE')
            core_api.CoreAPI(host).set_tun(None)
            host.tun_launcher.command('RESTORED')
        except Exception as exc:
            # No fallback while unverified capture could still be running.
            host.stop()
            if not self._restored():
                raise TunError(_reason(8)) from exc
            return str(exc) if isinstance(exc, TunError) else _reason(7)
