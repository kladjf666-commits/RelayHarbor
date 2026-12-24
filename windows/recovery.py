"""Crash recovery journal, system-proxy repair and owned-core orphan cleanup.

Only files under the current user's v3 data root are inspected. Orphan cleanup
uses an explicit instance record and the recorded PID/executable/port owner;
it never terminates processes by image name and never touches unrelated ones.
"""
import copy
import ctypes
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import time
from tempfile import NamedTemporaryFile

import core_host
import system_proxy

JOURNAL_VERSION = 1
JOURNAL_NAME = 'applying.bin'


class RecoveryError(Exception):
    pass


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _error(message):
    raise RecoveryError(message)


def _validate_journal(value):
    if not isinstance(value, dict) or value.get('version') != JOURNAL_VERSION:
        _error('事务恢复记录格式无效，未覆盖原记录。')
    phase = value.get('phase')
    if not isinstance(phase, str) or not re.fullmatch(r'[a-z_]{1,40}', phase):
        _error('事务恢复记录阶段无效。')
    operation = value.get('operation', '')
    if not isinstance(operation, str) or len(operation) > 80:
        _error('事务恢复记录操作无效。')
    host = value.get('host')
    if host is not None:
        if not isinstance(host, dict):
            _error('事务恢复记录实例信息无效。')
        clean_host = {}
        for key in ('pid', 'port', 'control_port'):
            number = host.get(key)
            if number is None:
                clean_host[key] = None
            elif (isinstance(number, bool) or not isinstance(number, int)
                  or not 0 <= number <= 2147483647):
                _error('事务恢复记录实例信息无效。')
            else:
                clean_host[key] = number
        for key in ('instance_id', 'directory', 'core'):
            text = host.get(key)
            if text is None:
                clean_host[key] = ''
            elif not isinstance(text, str) or len(text) > 4096:
                _error('事务恢复记录实例信息无效。')
            else:
                clean_host[key] = text
        host = clean_host
    return {
        'version': JOURNAL_VERSION,
        'phase': phase,
        'operation': operation,
        'updated_at': value.get('updated_at') if isinstance(value.get('updated_at'), str) else '',
        'host': host,
        'policy': copy.deepcopy(value.get('policy')) if isinstance(value.get('policy'), dict) else {},
        'error': value.get('error') if isinstance(value.get('error'), str) else '',
    }


def journal_path(data_root):
    return Path(data_root) / JOURNAL_NAME


def load_journal(data_root, protector):
    path = journal_path(data_root)
    if not path.is_file():
        return None
    if path.is_symlink():
        _error('事务恢复记录不能是符号链接。')
    try:
        raw = protector(path.read_bytes(), True)
        value = json.loads(raw.decode('utf-8'))
    except Exception:
        _error('事务恢复记录损坏或属于其他账户，未覆盖原记录。')
    return _validate_journal(value)


def write_journal(data_root, protector, record):
    clean = _validate_journal(dict(record, version=JOURNAL_VERSION))
    clean['updated_at'] = now_iso()
    path = journal_path(data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(clean, ensure_ascii=False, sort_keys=True).encode('utf-8')
    protected = protector(raw, False)
    temporary = None
    try:
        with NamedTemporaryFile(dir=str(path.parent), delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(protected)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(path))
        temporary = None
    except Exception:
        _error('无法保存事务恢复记录。')
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass
    return clean


def clear_journal(data_root):
    try:
        journal_path(data_root).unlink(missing_ok=True)
    except OSError:
        _error('无法清除事务恢复记录。')


def archive_corrupt_journal(data_root):
    path = journal_path(data_root)
    if not path.is_file():
        return ''
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target = Path(data_root) / ('applying.corrupt.{}.bin'.format(stamp))
    try:
        os.replace(str(path), str(target))
        return target.name
    except OSError:
        _error('无法保留损坏的事务恢复记录。')


def public_journal(record):
    if not isinstance(record, dict):
        return None
    host = record.get('host') if isinstance(record.get('host'), dict) else None
    summary = {
        'version': record.get('version'),
        'phase': record.get('phase'),
        'operation': record.get('operation'),
        'updatedAt': record.get('updated_at', ''),
        'error': record.get('error', ''),
    }
    if host:
        directory = host.get('directory') or ''
        summary['host'] = {
            'pid': host.get('pid'), 'port': host.get('port'),
            'instanceId': host.get('instance_id') or '',
            'directoryName': Path(directory).name if directory else '',
        }
    return summary


# --------------------------------------------------------------- proxy repair
def _record_summary(record):
    if record is None:
        return {'present': False}
    original = record.get('original') if isinstance(record.get('original'), dict) else None
    return {
        'present': True,
        'phase': record.get('phase'),
        'port': record.get('port'),
        'originalSummary': system_proxy.describe(original) if original else '',
        'plannedSummary': system_proxy.describe(record.get('planned'))
        if isinstance(record.get('planned'), dict) else '',
    }


def _save_proxy_record(proxy_ctl, record):
    try:
        proxy_ctl.save_record(record)
    except system_proxy.SystemProxyError:
        pass


def restore_proxy_record(proxy_ctl):
    """Restore only values owned by our record; preserve external edits."""
    try:
        record = proxy_ctl.load_record()
    except system_proxy.SystemProxyError as exc:
        return {'outcome': 'error', 'message': str(exc), 'record_remaining': True}
    if record is None:
        return {'outcome': 'none', 'message': '没有待恢复的系统代理记录。',
                'record_remaining': False}
    original = record.get('original')
    planned = record.get('planned')
    if not isinstance(original, dict) or not isinstance(planned, dict):
        return {'outcome': 'error', 'message': '系统代理恢复记录不完整，未覆盖当前设置。',
                'record_remaining': True}
    try:
        current = proxy_ctl.query()
    except system_proxy.SystemProxyError as exc:
        record['phase'] = 'failed'
        record['last_error'] = str(exc)
        _save_proxy_record(proxy_ctl, record)
        return {'outcome': 'error', 'message': '无法确认系统代理当前值：' + str(exc),
                'record_remaining': True}
    try:
        if system_proxy.same_exact(current, original):
            try:
                proxy_ctl.clear_record()
            except system_proxy.SystemProxyError as exc:
                return {'outcome': 'error', 'message': str(exc), 'record_remaining': True}
            return {'outcome': 'restored', 'message': '系统代理已是原值，未覆盖。',
                    'record_remaining': False}
        partial = (system_proxy.owned_partial(record, current)
                   and (record.get('phase') in ('applying', 'restoring')
                        or (record.get('partial') and record.get('actual')
                            and system_proxy.same_exact(current, record['actual']))))
        if (record.get('phase') == 'external_preserved' or
                not (system_proxy.matches_planned(planned, current) or partial)):
            if (current['fields']['proxy_server'] == planned['fields']['proxy_server']
                    and current['flags']['value'] & system_proxy.PROXY_TYPE_PROXY):
                return {'outcome': 'blocked_local_port',
                        'message': '外部设置仍指向本机端口，请先在系统设置中更换代理或关闭代理，再重试。',
                        'record_remaining': True}
            record['phase'] = 'external_preserved'
            record['actual'] = current
            record['last_error'] = ''
            _save_proxy_record(proxy_ctl, record)
            return {'outcome': 'external_preserved',
                    'message': '检测到系统代理已被外部修改，已保留外部值并停止接管。',
                    'record_remaining': True}
        record['phase'] = 'restoring'
        _save_proxy_record(proxy_ctl, record)
        try:
            proxy_ctl.write(original, expected=current)
            proxy_ctl.notify()
            back = proxy_ctl.query()
            record['actual'] = back
            if not system_proxy.same_exact(back, original):
                raise system_proxy.SystemProxyFailed('恢复后回读与原值不一致。')
            try:
                proxy_ctl.clear_record()
            except system_proxy.SystemProxyError as exc:
                return {'outcome': 'error', 'message': '系统代理原值已恢复，但恢复记录清除失败：' + str(exc),
                        'record_remaining': True}
            return {'outcome': 'restored', 'message': '已恢复系统代理原值。',
                    'record_remaining': False}
        except system_proxy.SystemProxyError as exc:
            record['phase'] = 'failed'
            record['last_error'] = str(exc)
            try:
                record['actual'] = proxy_ctl.query()
                record['partial'] = system_proxy.owned_partial(record, record['actual'])
            except system_proxy.SystemProxyError:
                pass
            _save_proxy_record(proxy_ctl, record)
            return {'outcome': 'error', 'message': '系统代理恢复失败：' + str(exc),
                    'record_remaining': True}
    except Exception as exc:
        try:
            record['phase'] = 'failed'
            record['last_error'] = '系统代理恢复失败。'
            _save_proxy_record(proxy_ctl, record)
        except Exception:
            pass
        return {'outcome': 'error', 'message': '系统代理恢复失败，记录已保留。',
                'record_remaining': True}


# ------------------------------------------------------- process/instance ops
class WindowsProcessOps:
    """Minimal PID-specific operations; no name-based process lookup."""

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_SYNCHRONIZE = 0x00100000
    PROCESS_TERMINATE = 0x0001
    STILL_ACTIVE = 259

    def __init__(self):
        self._kernel32 = None
        if os.name == 'nt':
            try:
                k = ctypes.WinDLL('kernel32', use_last_error=True)
                k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
                k.OpenProcess.restype = ctypes.c_void_p
                k.CloseHandle.argtypes = [ctypes.c_void_p]
                k.CloseHandle.restype = ctypes.c_int
                k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                k.WaitForSingleObject.restype = ctypes.c_uint32
                k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
                k.TerminateProcess.restype = ctypes.c_int
                k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
                k.GetExitCodeProcess.restype = ctypes.c_int
                k.QueryFullProcessImageNameW.argtypes = [
                    ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p,
                    ctypes.POINTER(ctypes.c_uint32)]
                k.QueryFullProcessImageNameW.restype = ctypes.c_int
                self._kernel32 = k
            except Exception:
                self._kernel32 = None

    def process_alive(self, pid):
        if (not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
                or self._kernel32 is None):
            return False
        handle = self._kernel32.OpenProcess(self.PROCESS_SYNCHRONIZE, False, pid)
        if not handle:
            # Access denied is not evidence of process exit.
            return ctypes.get_last_error() != 87
        try:
            return self._kernel32.WaitForSingleObject(handle, 0) != 0
        finally:
            self._kernel32.CloseHandle(handle)

    def process_image(self, pid):
        if (not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
                or self._kernel32 is None):
            return None
        handle = self._kernel32.OpenProcess(
            self.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            size = ctypes.c_uint32(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not self._kernel32.QueryFullProcessImageNameW(
                    ctypes.c_void_p(handle), 0,
                    ctypes.cast(buffer, ctypes.c_wchar_p), ctypes.byref(size)):
                return None
            return buffer.value
        finally:
            self._kernel32.CloseHandle(handle)

    def listener_pid(self, port):
        if (not isinstance(port, int) or isinstance(port, bool)
                or not 1 <= port <= 65535 or os.name != 'nt'):
            return None
        try:
            return core_host._loopback_listener_pid(port)
        except Exception:
            return None

    def terminate_verified(self, pid, path, port, expected_sha):
        if (not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0
                or self._kernel32 is None):
            return False
        handle = self._kernel32.OpenProcess(
            self.PROCESS_TERMINATE | self.PROCESS_SYNCHRONIZE |
            self.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            # Keep the handle open throughout the last identity checks.
            image = self.process_image(pid)
            if (not image or not expected_sha or
                    os.path.normcase(image) != os.path.normcase(path)):
                return False
            try:
                if core_host._sha256(Path(image)) != expected_sha:
                    return False
            except (OSError, core_host.CoreError):
                return False
            if self.listener_pid(port) != pid or self._kernel32.WaitForSingleObject(handle, 0) != 0x102:
                return False
            if not self._kernel32.TerminateProcess(handle, 1):
                return False
            return self._kernel32.WaitForSingleObject(handle, 4000) == 0
        finally:
            self._kernel32.CloseHandle(handle)


class _TestNoProcessOps:
    """Used only when recovery is invoked on a non-Windows test host."""
    def process_alive(self, pid):
        return False

    def process_image(self, pid):
        return None

    def listener_pid(self, port):
        return None

    def terminate(self, pid):
        return False


def default_process_ops():
    return WindowsProcessOps() if os.name == 'nt' else _TestNoProcessOps()


def _safe_instance_dir(root, entry):
    if entry.is_symlink() or not entry.is_dir():
        return None
    try:
        resolved = entry.resolve()
        root_resolved = root.resolve()
        if resolved.parent != root_resolved:
            return None
    except OSError:
        return None
    return entry


def inspect_instances(data_root):
    root = Path(data_root) / 'cores'
    if not root.is_dir():
        return []
    rows = []
    for entry in sorted(root.iterdir()):
        if not entry.name.startswith('rh-core-'):
            continue
        row = {'directoryName': entry.name, 'valid': False, 'phase': '', 'pid': None,
               'hostPid': None, 'port': None, 'instanceId': '', 'core': ''}
        if not _safe_instance_dir(root, entry):
            row['error'] = '目录不安全'
            rows.append(row)
            continue
        meta_path = entry / 'instance.json'
        if meta_path.is_symlink() or not meta_path.is_file():
            row['error'] = '缺少实例记录'
            rows.append(row)
            continue
        try:
            info = json.loads(meta_path.read_text(encoding='utf-8'))
            if not isinstance(info, dict):
                raise ValueError()
            instance_id = info.get('instance_id')
            if not isinstance(instance_id, str) or not re.fullmatch(r'[0-9a-f]{16}', instance_id):
                raise ValueError()
            if instance_id not in entry.name:
                raise ValueError()
            core = info.get('core')
            config = info.get('config')
            if not isinstance(core, str) or not Path(core).is_absolute():
                raise ValueError()
            if not isinstance(config, str) or not Path(config).is_absolute():
                raise ValueError()
            if Path(config).resolve().parent != entry.resolve():
                raise ValueError()
            for key in ('pid', 'host_pid'):
                value = info.get(key)
                if (isinstance(value, bool) or not isinstance(value, int) or value <= 0):
                    raise ValueError()
            port_value = info.get('port')
            if (port_value is not None and (
                    isinstance(port_value, bool) or not isinstance(port_value, int)
                    or not 1 <= port_value <= 65535)):
                raise ValueError()
            row.update({
                'valid': True, 'phase': info.get('phase', '') if isinstance(info.get('phase'), str) else '',
                'pid': info.get('pid'), 'hostPid': info.get('host_pid'),
                'port': info.get('port'), 'instanceId': instance_id,
                'core': Path(core).name,
                'corePath': core, 'directory': str(entry),
                'coreSha': info.get('sha256'),
                'hostAlive': None, 'coreAlive': None,
            })
        except Exception:
            row['error'] = '实例记录损坏或不匹配'
        rows.append(row)
    return rows


def cleanup_owners(data_root, process_ops=None, *, expected_core_sha=None,
                   stop_verified=True):
    """Stop only verified own core instances whose recorded host is gone."""
    ops = process_ops or default_process_ops()
    root = Path(data_root) / 'cores'
    report = {'stopped': 0, 'stale_removed': 0, 'unresolved': [],
              'instances': []}
    if not root.is_dir():
        return report
    info_rows = inspect_instances(data_root)
    by_name = {r['directoryName']: r for r in info_rows}
    for entry in sorted(root.iterdir()):
        if not entry.name.startswith('rh-core-'):
            continue
        row = by_name.get(entry.name)
        if not row:
            continue
        item = dict(row)
        item['action'] = 'none'
        report['instances'].append(item)
        if not row.get('valid'):
            report['unresolved'].append({'directoryName': entry.name, 'reason': row.get('error', '记录无效')})
            item['action'] = 'unresolved'
            continue
        host_alive = bool(ops.process_alive(row.get('hostPid')))
        item['hostAlive'] = host_alive
        if host_alive:
            item['action'] = 'host_active'
            continue
        pid = row.get('pid')
        port = row.get('port')
        core_path = row.get('corePath', '')
        core_alive = bool(ops.process_alive(pid))
        item['coreAlive'] = core_alive
        if core_alive:
            image = ops.process_image(pid)
            try:
                image_ok = (isinstance(image, str)
                            and os.path.normcase(os.path.abspath(image))
                            == os.path.normcase(os.path.abspath(core_path)))
            except Exception:
                image_ok = False
            listener = ops.listener_pid(port) if isinstance(port, int) else None
            if (not image_ok or listener != pid or
                    (expected_core_sha and expected_core_sha != row.get('coreSha'))):
                item['action'] = 'unresolved'
                report['unresolved'].append({
                    'directoryName': entry.name,
                    'reason': '进程身份或监听端口归属无法确认，未结束进程'})
                continue
            if not stop_verified:
                item['action'] = 'kept_own'
                continue
            stopped = (ops.terminate_verified(pid, core_path, port, expected_core_sha)
                       if isinstance(ops, WindowsProcessOps) else ops.terminate(pid))
            if not stopped or ops.process_alive(pid):
                item['action'] = 'unresolved'
                report['unresolved'].append({
                    'directoryName': entry.name, 'reason': '自有内核未能退出'})
                continue
            item['action'] = 'stopped'
            report['stopped'] += 1
            if port:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and ops.listener_pid(port) == pid:
                    time.sleep(0.05)
        # Remove only stale instance directory after its verified process is gone.
        try:
            if not _safe_instance_dir(root, entry):
                raise OSError()
            shutil.rmtree(str(entry))
            if item['action'] == 'none':
                item['action'] = 'stale_removed'
                report['stale_removed'] += 1
        except OSError:
            item['action'] = 'unresolved'
            report['unresolved'].append({
                'directoryName': entry.name, 'reason': '实例目录清理失败'})
    report['instances'] = [_public_instance(r) for r in report['instances']]
    return report


def protected_config_summary(data_root, protector, path_validator=None):
    try:
        import residential_policy
        store = residential_policy.ResidentialStore(
            Path(data_root) / 'residential.bin', protector)
        cfg = store.load()
    except Exception:
        return {'readable': False, 'configured': False, 'apps': 0,
                'firefox_bound': False, 'enabled': False, 'error': '住宅/应用配置无法读取'}
    apps = residential_policy.app_public_list(cfg, path_validator or (lambda p: Path(p).is_file()))
    return {
        'readable': True,
        'configured': bool(cfg.get('profile')),
        'enabled': bool(cfg.get('enabled')),
        'apps': len(apps),
        'residential_only_apps': sum(1 for a in apps if a.get('policy') == 'residential'),
        'firefox_bound': bool(cfg.get('firefox')),
    }


def _public_instance(row):
    return {k: v for k, v in row.items() if k not in ('corePath', 'directory', 'coreSha')}


def inspect_recovery(data_root, protector, proxy_ctl, *, path_validator=None,
                     process_ops=None):
    rows = [_public_instance(r) for r in inspect_instances(data_root)]
    protected = protected_config_summary(data_root, protector, path_validator)
    journal = None
    journal_error = ''
    try:
        journal = public_journal(load_journal(data_root, protector))
    except RecoveryError as exc:
        journal_error = str(exc)
    proxy_error = ''
    proxy_summary = {'present': False}
    try:
        proxy_summary = _record_summary(proxy_ctl.load_record())
    except system_proxy.SystemProxyError as exc:
        proxy_error = str(exc)
    ops = process_ops or default_process_ops()
    for row in rows:
        if row.get('valid'):
            row['hostAlive'] = bool(ops.process_alive(row.get('hostPid')))
            row['coreAlive'] = bool(ops.process_alive(row.get('pid')))
            # Public recovery status never exposes absolute personal paths.
    journal_present = journal_path(data_root).is_file()
    proxy_needs = proxy_summary.get('present') and proxy_summary.get('phase') not in (
        'restored', 'external_preserved')
    needs = bool(journal_present or journal_error or proxy_needs
                 or any(r.get('valid') and r.get('hostAlive') is False for r in rows))
    return {
        'required': needs,
        'journalPresent': journal_present,
        'journal': journal,
        'journalError': journal_error,
        'proxy': proxy_summary,
        'proxyError': proxy_error,
        'instances': rows,
        'protected': protected,
        'options': ['restore_network', 'continue_protection'],
        'mutationBlocked': bool(journal_present or journal_error),
    }


def repair(data_root, protector, proxy_ctl, *, mode='restore_network',
           process_ops=None, path_validator=None, expected_core_sha=None):
    if mode not in ('restore_network', 'continue_protection'):
        _error('恢复方式无效。')
    data_root = Path(data_root)
    journal_error = ''
    journal_record = None
    try:
        journal_record = load_journal(data_root, protector)
    except RecoveryError as exc:
        journal_error = str(exc)
    ops = process_ops or default_process_ops()
    instances = cleanup_owners(data_root, ops, expected_core_sha=expected_core_sha,
                               stop_verified=(mode == 'restore_network'))
    protected = protected_config_summary(data_root, protector, path_validator)
    result = {
        'mode': mode,
        'network_restored': False,
        'recovery_complete': False,
        'protection_preserved': bool(protected.get('readable')
                                     and (protected.get('apps', 0)
                                          or protected.get('firefox_bound'))),
        'proxy': {'outcome': 'not_requested', 'record_remaining': False,
                  'message': ''},
        'instances': instances,
        'protected': protected,
        'journal': public_journal(journal_record) if journal_record else None,
        'journal_error': journal_error,
        'message': '',
        'warning': '',
    }
    if mode == 'continue_protection':
        result['message'] = (
            '已保留保护配置与事务恢复记录，未恢复系统代理；请重新打开客户端完成受保护连接。'
            if result['protection_preserved'] else
            '未发现可继续保留的受保护应用或 Firefox 绑定；未修改系统代理。')
        result['warning'] = (
            '仅住宅 EXE 在受管连接恢复前不会被本工具单独阻断；请勿在未连接时使用。'
            if result['protection_preserved'] else '')
        return result
    # restore_network
    if any(row.get('hostAlive') for row in instances['instances']):
        result['message'] = '客户端仍在运行或无法确认已退出，请先安全退出再修复。'
        return result
    proxy_outcome = restore_proxy_record(proxy_ctl)
    result['proxy'] = proxy_outcome
    unresolved = bool(instances.get('unresolved'))
    proxy_ok = proxy_outcome['outcome'] in ('none', 'restored', 'external_preserved')
    if unresolved or not proxy_ok:
        result['message'] = '恢复尚未完成，已保留事务恢复记录。'
        result['warning'] = (
            '存在无法确认归属的自有实例或系统代理恢复失败；未强行结束其他进程。')
        if journal_error:
            result['warning'] += ' 损坏的事务记录仍保留。'
        return result
    if journal_error:
        archived = archive_corrupt_journal(data_root)
        result['archived_journal'] = archived
    elif journal_path(data_root).is_file():
        try:
            clear_journal(data_root)
        except RecoveryError as exc:
            result['message'] = '网络设置已恢复，但事务恢复记录清除失败。'
            result['warning'] = str(exc)
            return result
    result['network_restored'] = True
    result['recovery_complete'] = True
    result['message'] = '已停止已确认的自有残留内核并恢复/保留系统代理外部值；事务恢复记录已清除。'
    if result['protection_preserved']:
        result['warning'] = (
            '已结束受保护连接：仅住宅 EXE 在重新连接前不再被本工具阻断；'
            'Firefox 个人配置仍指向已停止的专用入口，不会回落到普通端口。')
    return result
