"""A dedicated, revocable proxy for one explicitly selected Firefox profile."""

from contextlib import contextmanager
import fcntl
import os
import stat

import firefox_binding as binding
import firefox_gate
import residential_policy
from core_host import CoreError


@contextmanager
def profile_lock(windows_lock):
    folder = windows_lock.parent
    if any(os.path.lexists(folder / name) for name in ('lock', 'parent.lock')):
        raise CoreError('检测到 Firefox 锁，请完全退出该配置再重试。')
    path = folder / '.parentlock'
    try:
        fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK, 0o600)
    except OSError:
        raise CoreError('无法独占 Firefox 个人配置。') from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise CoreError('Firefox 锁文件无效。')
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CoreError('请完全退出该 Firefox 配置。') from None
        yield
    finally:
        os.close(fd)


class Browser:
    def __init__(self, record):
        self.record = record
        self.gate = None
        if record:
            try:
                self.start(record['port'])
            except CoreError:
                # Keep the original record accessible for unbinding.
                pass

    def start(self, port):
        self.gate = firefox_gate.FirefoxGate()
        try:
            return self.gate.start(port)
        except Exception:
            self.close()
            raise CoreError('Firefox 专用端口被占用，请先退出浏览器并解除绑定。') from None

    def close(self):
        if self.gate:
            self.gate.close()
            self.gate = None

    def revoke(self):
        if self.gate:
            self.gate.revoke()

    def change(self, directory, publish):
        install = directory is not None
        if install == bool(self.record):
            raise CoreError('请先解除已有绑定，再选择其他个人配置。')
        self.revoke()
        record = dict(directory=directory, port=self.start(0)) if install else self.record
        try:
            with binding.change(record, install, lock_profile=profile_lock):
                if install and not binding.matches(record):
                    raise CoreError('Firefox 个人配置回读失败。')
                publish(record if install else None)
        except Exception:
            if install:
                self.close()
            raise
        if not install:
            self.close()
        self.record = record if install else None

    def arm(self, core, policy):
        entry = policy.firefox_listener
        if not entry:
            return
        if not self.gate or not binding.matches(self.record):
            raise CoreError('Firefox 专用入口或个人配置无法核验。')

        def valid():
            return binding.matches(self.record) and core.owns(entry['port'])

        call = firefox_gate.make_control_call(core, core.api, valid)
        try:
            self.gate.arm(entry, call, residential_policy.FRONT_EXIT_NAME)
        except Exception:
            raise CoreError('Firefox 住宅链路核验失败。') from None

    def state(self):
        if not self.record:
            return None
        return dict(directory=self.record['directory'], port=self.record['port'],
                    valid=bool(self.gate and binding.matches(self.record)),
                    armed=bool(self.gate and self.gate.pinned))
