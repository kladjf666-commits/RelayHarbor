"""Offline migration and network recovery plans. No privileged or launchctl calls."""

import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

import residential_policy
from core_host import CoreError


def _read(path, limit):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise CoreError('文件类型或所有者无法确认。')
        data = stream.read(limit + 1)
        if len(data) > limit:
            raise CoreError('迁移文件过大。')
        return data


def _replace(path, data):
    if data is None:
        path.unlink()
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


class LegacyMigration:
    """Only the residential endpoint is portable. Never start an old service."""

    def __init__(self, directory):
        folder = Path(directory)
        if folder.name != 'browser-switch' or not folder.is_absolute() or folder.is_symlink():
            raise CoreError('请选择旧版 browser-switch 目录。')
        self.folder = folder.resolve(strict=True)
        if not self.folder.is_dir() or self.folder.stat().st_uid != os.getuid():
            raise CoreError('无法确认旧版目录归属。')
        self.source = self.folder / 'residential.json'

    def preview(self):
        raw = _read(self.source, 16384)
        if not raw:
            raise CoreError('此旧版目录没有可导入的住宅配置。')
        profile = residential_policy.normalize_profile(json.loads(raw))
        markers = [name for name in ('browser-mode', 'browser-route.json', 'firefox-managed.json',
                                      'residential-mode', 'mac-firefox-profile.plist', 'switch.py')
                   if os.path.lexists(self.folder / name)]
        return {'protocol': profile['type'], 'credentials': bool(profile['username']),
                'markers': markers, 'digest': hashlib.sha256(raw).hexdigest()}

    def apply(self, store, normalize, expected, *, confirmed, old_stopped):
        # Caller holds the standalone writer lock throughout preview validation,
        # backup, readback and undo. Never adopt running routes or browser prefs.
        if not confirmed or not old_stopped():
            raise CoreError('需确认旧服务已停止。')
        raw = _read(self.source, 16384)
        if not raw or hashlib.sha256(raw).hexdigest() != expected:
            raise CoreError('旧配置已变更，请重新预览。')
        profile = residential_policy.normalize_profile(json.loads(raw))
        records, active, settings = store.load(normalize)
        if settings.get('enabled'):
            raise CoreError('请先关闭住宅 IP。')
        journal = store.root / 'migration.sealed'
        if os.path.lexists(journal):
            raise CoreError('存在上次迁移备份，未覆盖。')
        previous = _read(store.path, 32 << 20)
        with tempfile.TemporaryDirectory(dir=store.root) as folder:
            candidate = type(store)(Path(folder), store.helper, store.test_key)
            candidate.save(records, active, dict(settings, residential=profile, enabled=False))
            updated = candidate.path.read_bytes()
        receipt = dict(schema='mac-migration-1', after=hashlib.sha256(updated).hexdigest(),
                       previous=base64.b64encode(previous).decode() if previous else None)
        _replace(journal, store._crypt('seal', json.dumps(receipt).encode()))
        if _read(store.path, 32 << 20) != previous or not old_stopped():
            journal.unlink()
            raise CoreError('准备迁移时环境发生变化。')
        try:
            _replace(store.path, updated)
            if store.load(normalize)[2].get('residential') != profile:
                raise CoreError('住宅配置回读失败。')
        except Exception:
            if _read(store.path, 32 << 20) == updated:
                self.undo(store)
            raise

    @staticmethod
    def undo(store):
        journal = store.root / 'migration.sealed'
        data = _read(journal, 32 << 20)
        if not data:
            raise CoreError('没有可恢复的迁移备份。')
        receipt = json.loads(store._crypt('open', data))
        current = _read(store.path, 32 << 20)
        if (receipt.get('schema') != 'mac-migration-1' or not current or
                hashlib.sha256(current).hexdigest() != receipt['after']):
            raise CoreError('迁移后存档已改变，已保留新改动和备份。')
        previous = receipt['previous']
        _replace(store.path, base64.b64decode(previous, validate=True) if previous else None)
        journal.unlink()


def proxy_plan(services, port, *, confirmed):
    """Input keys are SCNetworkService IDs. Persist the plan before committing."""
    if not confirmed or type(port) is not int or not 1024 <= port <= 65535:
        raise CoreError('系统代理需要确认并核验本机端口。')
    result = {}
    for identifier, before in services.items():
        if before.get('ProxyAutoConfigEnable') or before.get('ProxyAutoDiscoveryEnable'):
            raise CoreError('检测到自动代理配置。')
        after = deepcopy(before)
        for kind in ('HTTP', 'HTTPS', 'SOCKS'):
            after.update({kind + 'Enable': 1, kind + 'Proxy': '127.0.0.1', kind + 'Port': port})
        result[identifier] = {'before': deepcopy(before), 'after': after}
    return result


def restore_plan(plan, current):
    """Restore whole protocol tuples only if they are still ours."""
    result = deepcopy(current)
    for service, snapshot in plan.items():
        if service not in current:
            continue
        for kind in ('HTTP', 'HTTPS', 'SOCKS'):
            keys = [kind + suffix for suffix in ('Enable', 'Proxy', 'Port')]
            if any(current[service].get(key) != snapshot['after'][key] for key in keys):
                continue
            for key in keys:
                if key in snapshot['before']:
                    result[service][key] = snapshot['before'][key]
                else:
                    result[service].pop(key, None)
    return result


def tun_candidate(port, *, vpn_active, protected_apps, dns=0, mtu=1400, stack=0):
    """Syntax-only plan with a placeholder descriptor. Never launch it."""
    from core import Core, native_tun
    from routing import deny_payload
    if (vpn_active or protected_apps or any(type(n) is not int for n in (port, dns, mtu, stack))
            or not 1024 <= port <= 65535 or not 1280 <= mtu <= 1500 or stack not in (0, 1, 2)):
        raise CoreError('当前环境不能核验 TUN 路由或应用归属。')
    core = Core(None, None, None, None)
    core.tun = native_tun(9999, 'utun7', stack, mtu, True, dns)
    core.tun_dns_servers = ['127.0.0.1'] if dns else None
    return core.payload(deny_payload(port))


def legacy_stopped():
    """Require an unloaded agent and a free legacy entry. Never unload an agent."""
    import socket
    import subprocess
    try:
        result = subprocess.run(['/bin/launchctl', 'print', f'gui/{os.getuid()}/local.oregon.browser-switch'],
                                timeout=3, capture_output=True)
        if result.returncode != 113 or b'Could not find service' not in result.stderr:
            return False
        with socket.socket() as test:
            test.bind(('127.0.0.1', 18758))
        return True
    except (OSError, subprocess.SubprocessError):
        return False
