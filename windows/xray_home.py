"""Optional Xray HTTP outbound. Both local hops are authenticated and TCP only."""
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile

import config_model
import core_host


ARCHIVE = 'Xray-windows-64.zip'
VERSION = '26.12.22'
SHA256 = '911102b2e68f91e38c44a54081657c25c586a1f4119a809b68e24c2e382a369d'
HERE = Path(__file__).resolve().parent
PACKAGE = HERE / ARCHIVE
if HERE.name == 'windows' and not PACKAGE.is_file():
    PACKAGE = HERE.parent / 'build' / 'offline' / 'xray' / ARCHIVE
LOCAL = '127.0.0.1'


def _error(message):
    raise config_model.ConfigError(message, field='$.residential.engine', code='xray')


def checked_archive():
    try:
        with PACKAGE.open('rb') as source:
            data = source.read(17059899 + 1)
    except OSError:
        _error('缺少 Xray v' + VERSION + '，请把官方 ' + ARCHIVE + ' 放在程序旁，或选择 Mihomo。')
    if hashlib.sha256(data).hexdigest() != SHA256:
        _error('Xray 压缩包校验失败，需官方 v' + VERSION + ' Windows x64 原包。')
    return data


class Home:
    timeline = None
    def __init__(self, front, ingress, upstream):
        self.front = front
        self.ingress = ingress
        self.upstream = upstream
        self._in_key = secrets.token_hex(24)
        self._out_key = secrets.token_hex(24)
        self._job = self._proc = self._folder = None

    def listener(self):
        return {'type': 'http', 'name': '__rh_home_upstream', 'listen': LOCAL,
                'port': self.upstream, 'proxy': self.front,
                'users': [{'username': 'front', 'password': self._out_key}]}

    def proxy(self, name):
        return {'type': 'socks5', 'name': name, 'server': LOCAL, 'port': self.ingress,
                'username': 'home', 'password': self._in_key, 'udp': False}

    def config(self, profile):
        # v26.12.22 uses flat HTTP settings. Only the residential outbound
        # is the default. Its transport must dial through the pinned front.
        endpoint = {'address': profile['server'], 'port': profile['port']}
        if profile.get('username'):
            endpoint.update({'user': profile['username'], 'pass': profile['password']})
        return {
            'log': {'loglevel': 'info', 'access': 'none'} if self.timeline else {'loglevel': 'none'},
            'inbounds': [{
                'protocol': 'socks', 'listen': LOCAL, 'port': self.ingress,
                'settings': {'auth': 'password', 'udp': False,
                             'users': [{'user': 'home', 'pass': self._in_key}]}}],
            'outbounds': [
                {'protocol': 'http', 'tag': 'home', 'settings': endpoint,
                 'streamSettings': {'sockopt': {'dialerProxy': 'front'}}},
                {'protocol': 'http', 'tag': 'front',
                 'settings': {'address': LOCAL, 'port': self.upstream,
                              'user': 'front', 'pass': self._out_key}}],
        }

    def start(self, profile):
        data = checked_archive()
        try:
            self._folder = tempfile.mkdtemp(prefix='RH-Xray-')
            core_host._restrict_directory(self._folder)
            binary = Path(self._folder) / 'xray.exe'
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                binary.write_bytes(archive.read('xray.exe'))
            self._job = core_host._new_job()
            self._proc = subprocess.Popen(
                [str(binary), 'run', '-format', 'json', '-c', 'stdin:'],
                cwd=self._folder, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE if self.timeline else subprocess.DEVNULL,
                stderr=subprocess.STDOUT, creationflags=core_host._creationflags(),
                env={k: v for k, v in os.environ.items()
                     if not k.upper().startswith(('XRAY_', 'XRAY.'))})
            core_host._assign_job(self._job, self._proc)
            if self.timeline:
                self.timeline.xray(self._proc, profile)
            with self._proc.stdin as pipe:
                pipe.write(json.dumps(self.config(profile)).encode('utf-8'))
            deadline = time.monotonic() + 5
            while self.running and time.monotonic() < deadline:
                pid = core_host._loopback_listener_pid(self.ingress)
                if pid == self._proc.pid:
                    return
                if pid is not None:
                    break
                time.sleep(0.05)
        except Exception:
            pass  # Never echo a configuration, command output or credentials.
        self.stop()
        _error('Xray 启动失败或未能确认本机端口归属，请检查内核权限和端口。')

    @property
    def running(self):
        return self._proc is not None and self._proc.poll() is None

    def verify(self, mihomo_pid):
        if (not self.running or not mihomo_pid
                or core_host._loopback_listener_pid(self.ingress) != self._proc.pid
                or core_host._loopback_listener_pid(self.upstream) != mihomo_pid):
            _error('未能核实 Xray 住宅与 Mihomo 前置的端口归属。')

    def stop(self):
        core_host._close_handle(self._job)
        self._job = None
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
                proc.stdin.close()
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None
