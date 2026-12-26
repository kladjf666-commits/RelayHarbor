"""RelayHarbor Windows standalone client.

The standalone core is independent of Clash Verge. Legacy v2 data is read only for an explicit, read-only migration
preview and confirmed migration; it is never used as v3 routing state.
Firefox preferences are managed only for the explicitly bound profile.
System proxy takeover requires explicit confirmation and a protected
recovery record.
"""
import copy
import ctypes as ct
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from tempfile import NamedTemporaryFile
import threading
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import config_model
import core_api
import core_host
import dashboard_probe
import diagnostics
import network_watch
import firefox_binding
import firefox_gate
import https_trust
import subscription_fetch
import subscription_policy
import subscription_vault
import subscriptions
import system_proxy
import tun_bridge
import residential_policy
import xray_home
import migration
import recovery

DEFAULT_VERSION = '1.2.4'


def _package_version():
    try:
        data = json.loads((HERE / 'package.json').read_text(encoding='utf-8-sig'))
        value = data.get('version')
        if isinstance(value, str) and re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?', value):
            return value
    except Exception:
        pass
    return DEFAULT_VERSION


PACKAGE_VERSION = _package_version()
CORE_SHA256 = '91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292'
CORE_VERSION = 'v1.19.35'
CORE_RELATIVE = ('mihomo', 'mihomo-windows-amd64-v1.exe')
DELAY_WORKERS = 4
DELAY_TIMEOUT_MAX_MS = 60000
SPEED_URL = 'https://cp.cloudflare.com/generate_204'

_TYPE_LABELS = {
    'select': '手动选择',
    'url-test': '自动测速',
    'fallback': '自动回退',
    'load-balance': '负载均衡',
    'relay': '链式代理',
}


class Problem(Exception):
    """A user-facing problem; the text is safe to display."""


class _Blob(ct.Structure):
    _fields_ = [('size', ct.c_uint32), ('data', ct.c_void_p)]


def dpapi_protect(data, decrypt=False):
    """Encrypt/decrypt with the current Windows account (DPAPI)."""
    if os.name != 'nt':
        raise Problem('选择记忆仅支持 Windows 当前账户加密。')
    buf = ct.create_string_buffer(data)
    src, dst = _Blob(len(data), ct.addressof(buf)), _Blob()
    api = ct.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise Problem('无法访问当前 Windows 账户的本地选择记忆。')
    try:
        return ct.string_at(dst.data, dst.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))


def _plain_protect(data, decrypt=False):
    return bytes(data)


def source_key_for(source):
    normalized = os.path.normcase(os.path.normpath(os.path.abspath(str(source))))
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


class SelectionStore:
    """Per-source, per-group last confirmed manual selection."""

    def __init__(self, path, protector=None):
        self.path = Path(path)
        self.protector = protector or dpapi_protect

    def _empty(self):
        return {'version': 1, 'sources': {}, 'fronts': {}}

    def load(self):
        if not self.path.is_file():
            return self._empty()
        try:
            raw = self.path.read_bytes()
            value = json.loads(self.protector(raw, True).decode('utf-8'))
            if not isinstance(value, dict) or value.get('version') != 1:
                return self._empty()
            sources = value.get('sources')
            if not isinstance(sources, dict):
                return self._empty()
            clean = {}
            for key, item in sources.items():
                if not isinstance(key, str) or not isinstance(item, dict):
                    continue
                groups = item.get('groups')
                if not isinstance(groups, dict):
                    continue
                clean[key] = {'groups': {g: n for g, n in groups.items()
                                         if isinstance(g, str) and isinstance(n, str)}}
                if isinstance(item.get('picked'), str) and item['picked'] in clean[key]['groups']:
                    clean[key]['picked'] = item['picked']
            fronts = {}
            raw_fronts = value.get('fronts')
            if isinstance(raw_fronts, dict):
                fronts = {key: node for key, node in raw_fronts.items()
                          if isinstance(key, str) and isinstance(node, str) and node}
            return {'version': 1, 'sources': clean, 'fronts': fronts}
        except Exception:
            # Unreadable or foreign-account memory is ignored, never trusted.
            return self._empty()

    def save(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf-8')
        protected = self.protector(raw, False)
        temporary = None
        try:
            with NamedTemporaryFile(dir=str(self.path.parent), delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(protected)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(str(temporary), str(self.path))
            temporary = None
        finally:
            if temporary is not None:
                try:
                    temporary.unlink()
                except OSError:
                    pass


def _safe_text(value, limit=300):
    if not isinstance(value, str):
        return ''
    text = value.replace('\r', ' ').replace('\n', ' ').strip()
    return text[:limit]


class StandaloneSession:
    """Owns one Mihomo instance, one imported local YAML and its memory."""

    def __init__(self, core_path, expected_sha256=CORE_SHA256,
                 expected_version=CORE_VERSION, *, data_root,
                 host_factory=None, api_factory=None, protector=None,
                 delay_workers=DELAY_WORKERS, fetcher=None,
                 system_proxy_adapter=None, path_validator=None,
                 v2_root=None, legacy_verge=None, recovery_process_ops=None):
        self.core_path = Path(core_path).resolve() if core_path is not None else None
        self.expected_sha256 = expected_sha256
        self.expected_version = expected_version
        self.data_root = Path(data_root)
        self.cores_root = self.data_root / 'cores'
        self.host_factory = host_factory
        self.api_factory = api_factory
        self.delay_workers = max(1, int(delay_workers))
        self.store = SelectionStore(self.data_root / 'selections.bin', protector)
        self.protector = self.store.protector
        self.vault = subscription_vault.Vault(self.data_root, self.protector)
        self.fetcher = fetcher if fetcher is not None else subscription_fetch.SubscriptionFetcher()
        self.proxy_ctl = system_proxy.SystemProxyController(
            system_proxy_adapter if system_proxy_adapter is not None
            else system_proxy.default_adapter(), self.protector, self.data_root)
        self._path_validator = path_validator or (lambda path: Path(path).is_file())
        self.v2_root = (Path(v2_root) if v2_root is not None
                        else default_v2_root(self.data_root))
        self.legacy_verge = Path(legacy_verge) if legacy_verge is not None else None
        self._migration_preview = None
        self._journal_pending = False
        self._journal_record = None
        self._journal_error = ''
        self._recovery_required = False
        self._recovery_result = None
        self._recovery_notice = ''
        self._recovery_process_ops = recovery_process_ops
        self.residential_store = residential_policy.ResidentialStore(
            self.data_root / 'residential.bin', self.protector)
        self.residential_config = residential_policy.empty_config()
        self._residential_error = ''
        self._residential_active = False
        self._active_builder = None
        self._firefox_gate = None
        self._firefox_gate_error = ''
        self._firefox_ctx = None
        self._firefox_cleanup_error = ''
        self._firefox_cleanup_result = None
        self._lock = threading.RLock()
        self._diag = diagnostics.Diagnostics(self.data_root)
        self._watch = network_watch.Watch()
        self._dashboard = dashboard_probe.Dashboard(self._lock)
        self._dashboard.log = self._diag.log
        self._atlas_sample = None

        self.model = None
        self.snapshot = None
        self.source_key = None
        self._memory = self.store._empty()
        self.registry = self.vault.empty()
        self.registry_error = ''
        self.active_id = None
        self.mode = 'rule'
        self._rule_digest = ''
        self._loaded_snapshot_sha = ''
        self._front_in_use = ''
        self._traffic = self._empty_traffic()
        self._next_traffic = 0.0
        self._proxy_record = None
        self._proxy_pending = None
        self._proxy_applied = False
        self._proxy_needs_restore = False
        self._proxy_repair_required = False
        self._proxy_takeover = 'local'
        self._tun = None
        self._proxy_status = 'idle'
        self._proxy_message = ''
        self._proxy_error = ''
        self._proxy_existing = ''
        self._proxy_original_summary = ''
        self._proxy_planned_port = 0
        self._proxy_external = False
        self._proxy_record_error = ''
        self._next_proxy_check = 0.0

        self.host = None
        self.api = None
        self.config_session = None
        self.active_result = None
        self.live_groups = None
        self.connected = False
        self.status = 'idle'
        self.error = ''
        self.notice = ''
        self._closed = False
        self._next_readback = 0.0

        self._executor = None
        self._delay_id = 0
        self._delay_epoch = 0
        self._delay = {'id': 0, 'active': False, 'cancelled': False,
                       'total': 0, 'done': 0, 'epoch': 0, 'results': {}}
        self._delay_apis = []
        self._delay_futures = []
        self._delay_host = None  # Owned only by a disconnected delay run.
        self._boot_registry()
        self._boot_proxy_record()
        self._load_residential()
        self._boot_recovery_state()
        self._boot_firefox_gate()
        self._boot_migration_preview()

    @staticmethod
    def _empty_traffic():
        return {
            'realtime': {'known': False, 'up': 0, 'down': 0,
                         'upTotal': 0, 'downTotal': 0},
            'session': {'known': False, 'upload': 0, 'download': 0, 'total': 0},
        }

    def _boot_registry(self, source=None):
        vault = self.vault if source is None else subscription_vault.Vault(source, self.protector)
        store = self.store if source is None else SelectionStore(source / 'selections.bin', self.protector)
        try:
            self.registry = vault.load()
        except subscription_vault.VaultError as exc:
            self.registry = self.vault.empty()
            self.registry_error = str(exc)
            self.error = str(exc)
            self.status = 'error'
            return
        self.mode = self.registry.get('normal_mode', 'rule')
        if self.mode not in subscription_policy.MODES:
            self.mode = 'rule'
        self._memory = store.load()
        active = self.registry.get('active_id')
        if not active:
            return
        self.active_id = active
        entry = self._entry(active)
        if entry is None:
            self.active_id = None
            return
        try:
            raw = vault.read_blob(entry['snapshot_file'], subscription_vault.SNAPSHOT_DIR)
            if subscription_vault.sha256_hex(raw) != entry['snapshot_sha256']:
                raise subscription_vault.VaultError('活动订阅快照校验失败。')
            model = subscription_vault.normalize_snapshot(raw, entry, vault)
        except Exception as exc:
            self.status = 'error'
            self.error = '活动订阅快照无法加载：' + self._describe_error(exc)
            return
        self.model = model
        self.snapshot = subscriptions.RawSnapshot(
            entry['source'] if entry['kind'] == 'local' else entry['display'],
            raw, entry['snapshot_sha256'])
        self.source_key = active
        self._loaded_snapshot_sha = self._revision(entry)
        self.status = 'imported'
        self.error = ''
        self.notice = '已恢复上次活动订阅：{}。'.format(entry['name'])

    def _boot_proxy_record(self):
        try:
            record = self.proxy_ctl.load_record()
        except system_proxy.SystemProxyError as exc:
            self._proxy_record_error = str(exc)
            self._proxy_status = 'record_error'
            self._proxy_error = self._proxy_record_error
            return
        if record is None:
            return
        self._proxy_record = record
        phase = record.get('phase')
        if isinstance(record.get('original'), dict):
            self._proxy_original_summary = system_proxy.describe(record['original'])
        try:
            self._proxy_planned_port = int(record.get('port') or 0)
        except (TypeError, ValueError):
            self._proxy_planned_port = 0
        if phase in ('applying', 'active', 'restoring', 'failed', 'repair_required'):
            self._proxy_needs_restore = True
            self._proxy_repair_required = True
            self._proxy_status = 'repair_required'
            self._proxy_message = '检测到上次系统代理恢复未确认，请使用「修复系统代理」重试。'
            self._proxy_error = _safe_text(str(record.get('last_error') or ''), 300)
        elif phase == 'external_preserved':
            self._proxy_external = True
            self._proxy_status = 'external'
            self._proxy_message = '上次系统代理被外部修改，外部值已保留。'

    def _load_residential(self):
        try:
            self.residential_config = self.residential_store.load()
            self._residential_error = ''
        except residential_policy.StoreError as exc:
            self.residential_config = residential_policy.empty_config()
            self._residential_error = str(exc)
            if self.status == 'idle':
                self.status = 'error'
                self.error = str(exc)

    # ---------------------------------------------------- migration / recovery
    def _boot_recovery_state(self):
        self._journal_pending = False
        self._journal_record = None
        self._journal_error = ''
        try:
            record = recovery.load_journal(self.data_root, self.protector)
        except recovery.RecoveryError as exc:
            self._journal_pending = True
            self._journal_error = str(exc)
        else:
            if record is not None:
                self._journal_pending = True
                self._journal_record = record
        if self._journal_pending:
            self._recovery_required = True
            message = ('事务恢复记录损坏或属于其他账户，需要独立修复。'
                       if self._journal_error else
                       '检测到上次事务未正常完成，已进入恢复检查；'
                       '请执行「恢复联网」或「保留保护配置」。')
            self.status = 'error'
            if not self.error:
                self.error = message
            elif message not in self.error:
                self.error = self.error + ' ' + message

    @staticmethod
    def _journal_host(host):
        if host is None:
            return None
        return {
            'pid': getattr(host, 'pid', None),
            'port': getattr(host, 'port', None),
            'control_port': getattr(host, 'control_port', None),
            'instance_id': getattr(host, 'instance_id', None) or '',
            'directory': getattr(host, 'directory', None) or '',
            'core': str(getattr(host, 'core_path', '') or ''),
        }

    def _journal_policy(self):
        cfg = self.residential_config if isinstance(self.residential_config, dict) else {}
        return {
            'residentialEnabled': bool(cfg.get('enabled')),
            'apps': len(cfg.get('apps', []) or []),
            'firefoxBound': bool(cfg.get('firefox')),
            'connected': bool(self.connected),
        }

    def _journal_write(self, phase, operation, host=None, error=''):
        self._diag.log.emit('transition', phase=phase, operation=operation,
                            pid=getattr(host, 'pid', None), error=diagnostics.clean(error))
        record = {
            'version': recovery.JOURNAL_VERSION,
            'phase': phase,
            'operation': operation,
            'host': self._journal_host(host),
            'policy': self._journal_policy(),
            'error': _safe_text(error, 200),
        }
        try:
            clean = recovery.write_journal(self.data_root, self.protector, record)
        except recovery.RecoveryError as exc:
            self._journal_error = str(exc)
            self._journal_pending = True
            return False
        self._journal_pending = True
        self._journal_record = clean
        self._journal_error = ''
        return True

    def _journal_clear(self):
        try:
            recovery.clear_journal(self.data_root)
        except recovery.RecoveryError as exc:
            self._journal_error = str(exc)
            return False
        self._journal_pending = False
        self._journal_record = None
        self._journal_error = ''
        return True

    def _recovery_blocked(self):
        if self._recovery_required:
            self.error = ('检测到上次事务未正常完成或恢复记录损坏，请先执行恢复检查/修复'
                          '（恢复联网或保留保护配置）。')
            return True
        return False

    def _boot_migration_preview(self):
        try:
            marker = migration.migration_status(self.data_root, self.protector)
        except Exception:
            marker = {'status': 'error'}
        if not migration.has_v2(self.v2_root) and marker.get('status') == 'none':
            self._migration_preview = None
            return
        if not migration.has_v2(self.v2_root):
            self._migration_preview = {
                'ok': False, 'available': False,
                'status': marker.get('status', 'none'),
                'blockers': [],
                'warnings': [],
                'target': {}, 'source': {},
            }
            return
        self._refresh_migration_preview()

    def _refresh_migration_preview(self):
        try:
            self._migration_preview = migration.preview(
                self.v2_root, self.data_root, self.protector,
                path_validator=self._path_validator,
                legacy_verge=self.legacy_verge)
        except migration.MigrationError as exc:
            self._migration_preview = {
                'ok': False, 'available': False, 'status': 'error',
                'blockers': [str(exc)], 'warnings': [],
                'source': {}, 'target': {},
            }
        return self._migration_preview

    def _migration_public(self):
        preview = copy.deepcopy(self._migration_preview) if isinstance(
            self._migration_preview, dict) else None
        try:
            marker = migration.migration_status(self.data_root, self.protector)
        except Exception as exc:
            marker = {'status': 'error', 'error': str(exc)}
        if preview is None:
            preview = {
                'ok': False, 'available': False,
                'status': marker.get('status', 'none'),
                'blockers': [], 'warnings': [], 'source': {}, 'target': {},
            }
        preview['marker'] = marker
        available = bool(preview.get('available', preview.get('ok')))
        idle = not self.connected and self.host is None
        clean = not self._recovery_required
        preview['can_apply'] = bool(
            preview.get('ok') and not preview.get('already_migrated')
            and idle and clean)
        preview['can_rollback'] = bool(
            marker.get('status') in ('complete', 'applying') and idle and clean)
        preview['available'] = available
        return preview

    def _recovery_state(self):
        return {
            'required': bool(self._recovery_required
                             or self._proxy_repair_required or self._proxy_record_error),
            'journalPresent': bool(self._journal_pending or self._journal_error),
            'journal': recovery.public_journal(self._journal_record),
            'journalError': self._journal_error if self._recovery_required else '',
            'proxyRepairRequired': bool(self._proxy_repair_required),
            'proxyRecordError': self._proxy_record_error,
            'mutationBlocked': bool(self._recovery_required),
            'last': copy.deepcopy(self._recovery_result),
            'notice': self._recovery_notice,
            'options': ['restore_network', 'continue_protection'],
        }

    def _reset_proxy_runtime(self):
        self._proxy_record = None
        self._proxy_pending = None
        self._proxy_applied = False
        self._proxy_needs_restore = False
        self._proxy_repair_required = False
        self._proxy_takeover = 'local'
        self._proxy_status = 'idle'
        self._proxy_message = ''
        self._proxy_error = ''
        self._proxy_existing = ''
        self._proxy_original_summary = ''
        self._proxy_planned_port = 0
        self._proxy_external = False
        self._proxy_record_error = ''

    def _reload_after_migration(self, message):
        self._cancel_delays_locked()
        self._clear_delay_results_locked()
        self._stop_firefox_gate_locked()
        self.model = None
        self.snapshot = None
        self.source_key = None
        self.active_id = None
        self._memory = self.store._empty()
        self.registry = self.vault.empty()
        self.registry_error = ''
        self._rule_digest = ''
        self._loaded_snapshot_sha = ''
        self._front_in_use = ''
        self._traffic = self._empty_traffic()
        self._next_traffic = 0.0
        self.live_groups = None
        self.config_session = None
        self.active_result = None
        self.connected = False
        self._residential_active = False
        self._replace_builder(None)
        self._firefox_ctx = None
        self._firefox_cleanup_error = ''
        self._firefox_cleanup_result = None
        self.error = ''
        self.status = 'idle'
        self._boot_registry()
        self._load_residential()
        self._boot_firefox_gate()
        self._refresh_migration_preview()
        if not self.error:
            self.status = 'imported' if self.model is not None else 'idle'
        self.notice = message

    def migration_preview(self):
        with self._lock:
            self._check_core()
            self._refresh_migration_preview()
            return self.state()

    def migration_apply(self, confirm=False, expected_plan=None):
        with self._lock:
            self._check_core()
            if self.connected or self.host is not None:
                self.error = '请先断开本机代理端口和系统代理后再迁移。'
                return self.state()
            if self._recovery_blocked():
                return self.state()
            if confirm is not True:
                self.error = '请先只读预览并明确确认迁移。'
                return self.state()
            if not isinstance(self._migration_preview, dict):
                self.error = '请先执行只读迁移预览。'
                return self.state()
            preview = self._refresh_migration_preview()
            if not preview.get('ok'):
                self.error = '迁移未执行：' + '；'.join(preview.get('blockers') or ['存在冲突'])
                return self.state()
            plan_id = expected_plan if isinstance(expected_plan, str) else preview.get('plan_id')
            try:
                result = migration.apply_migration(
                    self.v2_root, self.data_root, self.protector,
                    confirm=True, path_validator=self._path_validator,
                    legacy_verge=self.legacy_verge, expected_plan=plan_id)
            except Exception as exc:
                self.error = '迁移失败，旧版数据未修改：' + self._safe_detail(exc)
                self.notice = ''
                return self.state()
            if result.get('already_migrated'):
                self.notice = 'v3 已完成同一份 v2 数据迁移，未重复写入。'
            else:
                self.notice = '已迁移 v2 数据到 v3（默认未连接、未接管系统代理）。'
            self._reload_after_migration(self.notice)
            return self.state()

    def migration_rollback(self, confirm=False):
        with self._lock:
            self._check_core()
            if self.connected or self.host is not None:
                self.error = '请先断开本机代理端口和系统代理后再回退。'
                return self.state()
            if self._recovery_blocked():
                return self.state()
            if confirm is not True:
                self.error = '回退需要明确确认。'
                return self.state()
            try:
                result = migration.rollback_migration(
                    self.v2_root, self.data_root, self.protector, confirm=True)
            except Exception as exc:
                self.error = '回退失败：' + self._safe_detail(exc)
                return self.state()
            warnings = result.get('warnings') or []
            message = result.get('message', '已回退 v3 迁移文件。')
            if warnings:
                message += ' ' + '；'.join(str(w) for w in warnings)
            self._reload_after_migration(message)
            return self.state()

    def repair_recovery(self, mode='restore_network', confirm=False):
        with self._lock:
            self._check_core()
            if mode not in ('restore_network', 'continue_protection'):
                self.error = '恢复方式无效。'
                return self.state()
            if self.connected or self.host is not None:
                self.error = '当前仍连接本机代理端口，请先安全断开后再执行恢复检查。'
                return self.state()
            if mode == 'restore_network' and confirm is not True:
                self.error = '恢复联网需要明确确认。'
                return self.state()
            try:
                result = recovery.repair(
                    self.data_root, self.protector, self.proxy_ctl, mode=mode,
                    process_ops=self._recovery_process_ops,
                    expected_core_sha=self.expected_sha256,
                    path_validator=self._path_validator)
            except recovery.RecoveryError as exc:
                self.error = str(exc)
                return self.state()
            self._recovery_result = result
            if mode == 'restore_network' and result.get('recovery_complete'):
                self._journal_pending = False
                self._journal_record = None
                self._journal_error = ''
                self._recovery_required = False
                self._reset_proxy_runtime()
                self._boot_proxy_record()
                self._recovery_notice = result.get('message', '')
                if result.get('warning'):
                    self._recovery_notice += ' ' + result['warning']
                self.error = ''
                self.notice = self._recovery_notice
                if self.status == 'error':
                    self.status = 'imported' if self.model is not None else 'idle'
                return self.state()
            message = result.get('message', '')
            if result.get('warning'):
                message += ' ' + result['warning']
            self._recovery_notice = message
            self.notice = message
            if mode == 'continue_protection':
                self._recovery_required = bool(self._journal_pending or self._journal_error)
                self.status = 'error' if self._recovery_required else (
                    'imported' if self.model is not None else 'idle')
                self.error = message if self._recovery_required else ''
            else:
                self.status = 'error'
                self.error = message or '恢复尚未完成，已保留事务恢复记录。'
            return self.state()

    @staticmethod
    def _safe_detail(exc):
        if isinstance(exc, (migration.MigrationError, recovery.RecoveryError)):
            return str(exc)
        return '操作未完成，请检查数据目录和权限后重试。'

    # ------------------------------------------------------- Firefox gateway
    def _firefox_record(self):
        cfg = self.residential_config if isinstance(self.residential_config, dict) else {}
        record = cfg.get('firefox')
        return record if isinstance(record, dict) else None

    @staticmethod
    def _firefox_matches_record(record):
        if not isinstance(record, dict):
            return False
        try:
            return bool(firefox_binding.matches(record))
        except Exception:
            return False

    def _boot_firefox_gate(self):
        record = self._firefox_record()
        if record is None:
            self._stop_firefox_gate_locked()
            return
        self._start_firefox_gate_locked(record.get('port'))

    def _start_firefox_gate_locked(self, port=None):
        if self._firefox_gate is not None and self._firefox_gate.running:
            if not port or self._firefox_gate.port == port:
                return True
            self._stop_firefox_gate_locked()
        try:
            gate = firefox_gate.FirefoxGate()
        except Exception:
            self._firefox_gate_error = 'Firefox 专用入口线程无法启动，保护状态无法确认。'
            return False
        try:
            requested = int(port) if isinstance(port, int) and not isinstance(port, bool) else 0
            if requested:
                actual = gate.start(requested)
                if actual != requested:
                    raise OSError('port mismatch')
            else:
                actual = 0
                last_error = None
                for attempt in range(24):
                    candidate = 0 if attempt == 0 else 49152 + secrets.randbelow(16384)
                    try:
                        actual = gate.start(candidate)
                        break
                    except OSError as exc:
                        last_error = exc
                        continue
                if not actual:
                    raise last_error or OSError('port allocation failed')
        except Exception:
            try:
                gate.close()
            except Exception:
                pass
            self._firefox_gate_error = (
                'Firefox 专用入口端口不可用，保护状态无法确认。请退出占用该端口的程序后重试或解绑配置。')
            return False
        self._firefox_gate = gate
        self._firefox_gate_error = ''
        return True

    def _stop_firefox_gate_locked(self):
        gate = self._firefox_gate
        self._firefox_gate = None
        self._firefox_gate_error = ''
        self._firefox_ctx = None
        if gate is not None:
            try:
                gate.close()
            except Exception:
                pass

    def _ensure_firefox_gate_locked(self):
        record = self._firefox_record()
        if record is None:
            self._stop_firefox_gate_locked()
            return True
        if (self._firefox_gate is not None and self._firefox_gate.running
                and self._firefox_gate.port == record.get('port')):
            return True
        return self._start_firefox_gate_locked(record.get('port'))

    def _revoke_firefox_locked(self):
        gate = self._firefox_gate
        if gate is not None:
            try:
                gate.revoke()
            except Exception:
                pass

    @staticmethod
    def _copy_firefox_ctx(ctx):
        if not isinstance(ctx, dict):
            return None
        return {
            'entry': copy.deepcopy(ctx.get('entry')),
            'call': ctx.get('call'),
            'tag_pattern': ctx.get('tag_pattern'),
            'host': ctx.get('host'),
            'api': ctx.get('api'),
            'port': ctx.get('port'),
        }

    def _rearm_firefox_ctx_locked(self, ctx):
        gate = self._firefox_gate
        if not isinstance(ctx, dict) or gate is None or not gate.running:
            self._firefox_ctx = None
            return False
        try:
            gate.arm(copy.deepcopy(ctx['entry']), ctx['call'], ctx['tag_pattern'])
            self._firefox_ctx = self._copy_firefox_ctx(ctx)
            return True
        except Exception:
            self._firefox_ctx = None
            return False

    def _firefox_state(self):
        record = self._firefox_record()
        gate = self._firefox_gate
        if record is None:
            return {
                'bound': False, 'status': 'off', 'statusLabel': '未绑定',
                'verified': False, 'blocked': False, 'port': 0, 'directory': '', 'directoryName': '',
                'profilePath': '', 'profileMissing': False,
                'profileModified': False, 'message': '未绑定 Firefox 个人配置。',
                'error': '', 'rejected': gate.rejected if gate is not None else 0,
                'lastVerified': '', 'cleanupError': self._firefox_cleanup_error,
            }
        ff_app = next((app for app in self.residential_config.get('apps', [])
                       if app.get('adapter') == residential_policy.FIREFOX_ADAPTER), None)
        profile_path = ff_app.get('path', '') if isinstance(ff_app, dict) else ''
        directory = record.get('directory', '') if isinstance(record.get('directory'), str) else ''
        try:
            from pathlib import Path
            directory_name = Path(directory).name if directory else ''
        except Exception:
            directory_name = ''
        profile_missing = False
        try:
            if profile_path:
                profile_missing = not bool(self._path_validator(profile_path))
        except Exception:
            profile_missing = True
        profile_ok = self._firefox_matches_record(record)
        profile_modified = not profile_ok and not profile_missing
        gate_ready = bool(gate is not None and gate.running
                          and gate.port == record.get('port'))
        verified = bool(
            profile_ok and not profile_missing and self._firefox_ctx is not None and gate_ready
            and gate.pinned == self._firefox_ctx.get('entry')
            and not self._firefox_cleanup_error
            and self.residential_config.get('enabled') and self.connected
            and self._residential_active)
        if self._firefox_cleanup_error:
            status, label = 'error', '受保护连接清理未确认'
            message = self._firefox_cleanup_error
        elif profile_missing:
            status, label = 'modified', 'Firefox 已失效 · 未确认'
            message = 'Firefox 程序路径已失效，专用入口未确认，请重新选择或移除绑定。'
        elif not profile_ok:
            status, label = 'modified', '配置已变化 · 未确认'
            message = 'Firefox 个人配置已被占用、外部修改或丢失，专用入口未确认，未覆盖外部修改。'
        elif not gate_ready:
            status, label = 'error', '入口不可用'
            message = self._firefox_gate_error or 'Firefox 专用入口未监听，保护状态无法确认。'
        elif not self.residential_config.get('enabled'):
            status, label = 'saved', '已绑定 · 住宅关闭 · 入口阻断'
            message = 'Firefox 专用入口已阻断；开启住宅并连接后再核验。'
        elif not self.connected or not self._residential_active:
            status, label = 'saved', '已绑定 · 待连接 · 入口阻断'
            message = 'Firefox 专用入口等待连接和链路核验。'
        elif verified:
            status, label = 'loaded', '入口已核验'
            message = 'Firefox 专用入口已加载并通过链路核验。'
        else:
            status, label = 'blocked', '入口未确认'
            message = self._firefox_gate_error or 'Firefox 专用入口尚未通过链路核验，当前阻断。'
        if status in ('saved', 'blocked') and self.error and not verified:
            label = '入口未确认'
            message = 'Firefox 专用入口状态无法确认：' + self.error
        return {
            'bound': True, 'status': status, 'statusLabel': label,
            'verified': verified,
            'blocked': (status in ('saved', 'blocked') and not self.error),
            'port': int(record.get('port') or 0),
            'directory': directory, 'directoryName': directory_name,
            'profilePath': profile_path, 'profileMissing': profile_missing,
            'profileModified': profile_modified, 'message': message,
            'error': message if status in ('error', 'modified') else '',
            'rejected': gate.rejected if gate is not None else 0,
            'lastVerified': gate.last_verified if gate is not None else '',
            'cleanupError': self._firefox_cleanup_error,
        }

    @staticmethod
    def _process_paths_for_config(config):
        wanted = set()
        apps = config.get('apps', []) if isinstance(config, dict) else []
        for app in apps:
            if not isinstance(app, dict):
                continue
            if app.get('policy') != 'residential':
                continue
            if app.get('adapter') == residential_policy.FIREFOX_ADAPTER:
                continue
            try:
                wanted.add(residential_policy.normalize_app_path(app.get('path')))
            except Exception:
                continue
        return wanted

    def _picked_group(self, key):
        return self._memory.get('sources', {}).get(key, {}).get('picked', '')

    def _follow_selection(self, key):
        return bool(self._picked_group(key) or self._remembered_front(key))

    def _picked_target(self, model, key, selection=None):
        # Keep the last explicit choice separate from incidental controller defaults.
        name = next(iter(selection)) if selection else self._picked_group(key)
        choices = {**self._remembered_for(key), **(selection or {})}
        groups = model.groups()
        seen = set()
        while name in groups:
            if name in seen:
                return ''
            seen.add(name)
            group = groups[name]
            if group.get('type') != 'select':
                return name
            member = choices.get(name)
            if member not in model.expected_group_members(group):
                return name if member is None else ''
            name = member
        return name if name in model.proxy_names() else ''

    def _residential_front(self, model=None, key=None, override=None):
        model = self.model if model is None else model
        if model is None:
            return ''
        key = self.source_key if key is None else key
        proxies = set(model.proxy_names())
        if override is not None:
            return override if override in proxies or override in model.groups() else ''
        if self._picked_group(key):
            return self._picked_target(model, key)
        stored = self._remembered_front(key)
        if stored:
            return stored if stored in proxies else ''
        # An unrelated selector or the first proxy is not evidence of a
        # residential front. Only follow an unambiguous terminal route.
        if not model.rules:
            return ''
        final = config_model.rule_metadata(model.rules[-1])
        if final['kind'] not in ('MATCH', 'FINAL'):
            return ''
        target = final['target']
        groups = model.groups()
        seen = set()
        while target in groups:
            if target in seen:
                return ''
            seen.add(target)
            group = groups[target]
            members = model.expected_group_members(group)
            if len(members) != 1 or any(group.get(k) for k in
                    ('filter', 'exclude-filter', 'exclude-type', 'include-all', 'include-all-proxies')):
                return ''
            target = next(iter(members))
        return target if target in proxies else ''

    def _residential_state(self):
        cfg = self.residential_config if isinstance(self.residential_config, dict) else {}
        enabled = bool(cfg.get('enabled'))
        loaded = bool(self.connected and self._residential_active)
        if self._residential_error:
            status = 'error'
        elif not enabled:
            status = 'off'
        elif loaded:
            status = 'loaded'
        else:
            status = 'saved'
        apps = residential_policy.app_public_list(cfg, self._path_validator)
        profiles = [dict(residential_policy.profile_public(row['profile']),
                         id=row['id'], name=row['name'])
                    for row in residential_policy.profile_entries(cfg)]
        profile = profiles[0] if profiles else None
        mode = cfg.get('mode', 'rule')
        front = self._residential_front(self.model, self.source_key) if self.model else ''
        return {
            'configured': profile is not None,
            'xrayAvailable': xray_home.PACKAGE.is_file(),
            'enabled': enabled,
            'loaded': loaded,
            'status': status,
            'mode': mode,
            'modeLabel': '住宅全局' if mode == 'global' else '住宅规则',
            'pausedNormalMode': enabled,
            'profile': profile,
            'profiles': profiles,
            'front': front,
            'apps': apps,
            'message': (self._residential_error or (
                ('住宅已开启并已加载；但受保护连接清理未确认：' + self._firefox_cleanup_error)
                if (loaded and self._firefox_cleanup_error) else
                '住宅已开启并已加载' if loaded else
                '住宅已打开（尚未连接，未加载）' if enabled else
                '住宅已关闭；仅住宅应用保持拒绝')),
            'error': self._residential_error,
        }

    def _residential_app_public(self):
        return residential_policy.app_public_list(
            self.residential_config if isinstance(self.residential_config, dict)
            else residential_policy.empty_config(), self._path_validator)

    def _policy_builder_factory(self, host, model, key, *, normal_mode=None,
                                normal_front=None, res_config=None,
                                front_override=None):
        res_cfg = copy.deepcopy(res_config if res_config is not None
                               else self.residential_config)
        mode = self.mode if normal_mode is None else normal_mode
        if normal_front is None:
            nf = (front_override if front_override is not None
                  else self._effective_front(model, key,
                                             self.live_groups if self.connected else None))
        else:
            nf = normal_front
        rf = self._residential_front(model, key, front_override)
        ff_record = res_cfg.get('firefox') if isinstance(res_cfg, dict) else None
        ff_port = (ff_record.get('port') if isinstance(ff_record, dict) else None)
        def make():
            own = [p for p in (host.port,
                               getattr(host, 'control_port', None),
                               ff_port) if isinstance(p, int) and p > 0]
            builder = residential_policy.PolicyBuilder(
                model, port=host.port, own_ports=own,
                normal_mode=mode, normal_front=nf if mode == 'global' else '',
                residential_enabled=bool(res_cfg.get('enabled')),
                residential_mode=res_cfg.get('mode', 'rule'),
                follow_selection=front_override is not None or self._follow_selection(key),
                residential_front=rf, profile=res_cfg.get('profile'),
                apps=res_cfg.get('apps', []), path_validator=self._path_validator)
            if getattr(self, '_diagnostic_only', False):
                builder.isolated_check = True
            return builder
        return make

    def _persist_residential_locked(self, config):
        try:
            self.residential_store.save(config)
            self.residential_config = config
            self._residential_error = ''
            return ''
        except residential_policy.StoreError as exc:
            return str(exc)

    def _proxy_state(self):
        adapter = getattr(self.proxy_ctl, 'adapter', None)
        available = True
        try:
            if hasattr(adapter, 'available_hint'):
                available = bool(adapter.available_hint())
        except Exception:
            available = False
        return {
            'adapterAvailable': available,
            'takeover': self._proxy_takeover if self._proxy_status == 'applied' else 'local',
            'applied': self._proxy_applied and self._proxy_status == 'applied',
            'status': self._proxy_status,
            'confirmRequired': self._proxy_pending is not None,
            'repairRequired': bool(self._proxy_repair_required),
            'external': bool(self._proxy_external),
            'existing': self._proxy_existing or self._proxy_original_summary,
            'message': self._proxy_message,
            'error': self._proxy_error,
            'originalSummary': self._proxy_original_summary,
            'plannedAddress': ('127.0.0.1:{}'.format(self._proxy_planned_port)
                               if self._proxy_planned_port else ''),
            'recordPresent': bool(self._proxy_record is not None
                                  or self._proxy_applied
                                  or self._proxy_repair_required),
        }

    def _entry(self, ident):
        if not isinstance(self.registry, dict):
            return None
        for entry in self.registry.get('subscriptions', []):
            if isinstance(entry, dict) and entry.get('id') == ident:
                return entry
        return None

    def _active_entry(self):
        return self._entry(self.active_id) if self.active_id else None

    def _remembered_for(self, key):
        entry = self._memory.get('sources', {}).get(key or '', {})
        groups = entry.get('groups', {})
        return groups if isinstance(groups, dict) else {}

    def _remembered(self):
        return self._remembered_for(self.source_key)

    def _remembered_front(self, key=None):
        fronts = self._memory.get('fronts', {})
        value = fronts.get(key if key is not None else (self.source_key or ''), '')
        return value if isinstance(value, str) else ''

    def _effective_front(self, model=None, key=None, groups=None):
        if self.connected and self.mode == 'global' and self._front_in_use:
            return self._front_in_use
        model = model if model is not None else self.model
        key = key if key is not None else self.source_key
        if model and self._picked_group(key):
            return self._picked_target(model, key)
        return subscription_policy.derive_front(
            model, self._remembered_front(key),
            groups if groups is not None else (self.live_groups if self.connected else None))

    def _save_memory(self):
        try:
            self.store.save(self._memory)
            return True
        except Exception:
            return False

    def _forget_selection(self, ident):
        sources = self._memory.get('sources', {})
        fronts = self._memory.get('fronts', {})
        changed = False
        if isinstance(sources, dict) and ident in sources:
            sources.pop(ident, None)
            changed = True
        if isinstance(fronts, dict) and ident in fronts:
            fronts.pop(ident, None)
            changed = True
        if changed:
            self._save_memory()

    def _manual_groups(self):
        if self.model is None:
            return []
        return [g for g in self.model.proxy_groups
                if str(g.get('type', '')).lower() == 'select']

    def _group_rows(self):
        if self.model is None:
            return []
        remembered = self._remembered()
        actual = self.live_groups if self.connected else None
        rows = []
        for group in self.model.proxy_groups:
            name = group['name']
            kind = str(group.get('type', 'select')).lower()
            manual = kind == 'select'
            if isinstance(actual, dict) and isinstance(actual.get(name), dict):
                item = actual[name]
                members = [m for m in (item.get('all') or []) if isinstance(m, str)]
                now = item.get('now') if isinstance(item.get('now'), str) else ''
            else:
                members = self.model.expected_group_members(group)
                chosen = remembered.get(name) if manual else None
                now = chosen if chosen in members else ''
            rows.append({
                'name': name,
                'type': kind,
                'typeLabel': _TYPE_LABELS.get(kind, kind),
                'readOnly': not manual,
                'now': now or '',
                'members': members,
            })
        return rows

    def _delay_state(self):
        run = self._delay
        results = [dict(item) for node, item in run.get('results', {}).items()
                   if node != run.get('home')]
        return results, {'id': run.get('id', 0), 'active': bool(run.get('active')),
                         'speed': bool(run.get('speed')), 'quiet': bool(run.get('quiet')),
                         'cancelled': bool(run.get('cancelled')),
                         'total': int(run.get('total', 0)), 'done': int(run.get('done', 0))}

    def _usage_copy(self, entry):
        usage = entry.get('usage') if isinstance(entry, dict) else None
        if not isinstance(usage, dict):
            return subscription_fetch.unknown_usage()
        result = subscription_fetch.unknown_usage()
        for key, value in usage.items():
            if key in result:
                result[key] = value
        return result

    def _subscriptions_state(self):
        rows = []
        if not isinstance(self.registry, dict):
            return rows
        for entry in self.registry.get('subscriptions', []):
            if not isinstance(entry, dict):
                continue
            active = entry.get('id') == self.active_id
            usage = self._usage_copy(entry)
            rows.append({
                'id': entry['id'],
                'name': entry['name'],
                'kind': entry['kind'],
                'display': entry['display'],
                'active': bool(active),
                'pending': bool(active and self._loaded_snapshot_sha
                                and self._revision(entry) != self._loaded_snapshot_sha),
                'updatedAt': entry.get('updated_at', ''),
                'lastAttemptAt': entry.get('last_attempt_at', ''),
                'refreshStatus': entry.get('refresh_status', 'never'),
                'refreshError': entry.get('refresh_error', ''),
                'usage': usage,
                'usageText': subscription_vault.usage_summary(usage),
            })
        return rows

    def _traffic_copy(self):
        return {
            'realtime': dict(self._traffic.get('realtime', {})),
            'session': dict(self._traffic.get('session', {})),
        }

    def _dashboard_route(self, groups):
        if not self.connected or self.host is None or not self.host.pid:
            return None
        return (self.host.port, self.host.pid, id(self.host), self.active_id,
                self._loaded_snapshot_sha, self._rule_digest, self.mode,
                self._effective_front(), self._residential_active, id(self._active_builder),
                self._tun is not None, self._proxy_applied,
                tuple((g['name'], g['now']) for g in groups))

    def _atlas_dialers(self):
        if self.connected and self._residential_active and self._active_builder is not None:
            return self._active_builder.atlas_dialers()
        return {}

    def _atlas_revision(self, groups):
        identity = (self._dashboard_route(groups), self.active_id, self.source_key, self.mode,
                    self._loaded_snapshot_sha, tuple((g['name'], g['now']) for g in groups),
                    self._effective_front(), self.residential_config.get('enabled'),
                    self.residential_config.get('mode'), self._residential_active)
        return hashlib.sha256(repr(identity).encode('utf-8', 'replace')).hexdigest()

    def _home_speed_route(self, groups):
        """Only changes to the measured outbound invalidate its latency."""
        dialers = self._atlas_dialers()
        target = residential_policy.FRONT_EXIT_NAME
        if target not in dialers:
            if len(dialers) != 1:
                return '', '', ''
            target = next(iter(dialers))
        front = dialers[target]
        # A selector used by this outbound matters. Other url-test/fallback
        # groups may switch their 'now' as a consequence of the speed test.
        selected = {row['name']: row['now'] for row in groups}
        path = [front]
        while path[-1] in selected:
            member = selected[path[-1]]
            if not member or member in path:
                return '', '', ''
            path.append(member)
        identity = (self.active_id, self.source_key, self._loaded_snapshot_sha,
                    id(self.host), self.host.pid, self.host.port, id(self._active_builder),
                    self._tun is not None, self.residential_config.get('mode'), target, path)
        return target, front, hashlib.sha256(repr(identity).encode('utf-8', 'replace')).hexdigest()

    def _atlas_state(self, groups):
        sample = self._atlas_sample
        fresh = (self.connected and sample is not None and time.monotonic() < sample[0]
                 and sample[1] == self._dashboard_route(groups)
                 and sample[2] == id(self._active_builder))
        revision = self._atlas_revision(groups)
        target, front, home_revision = self._home_speed_route(groups)
        home = self._delay.get('results', {}).get(target) if (
            target and self._delay.get('home') == target
            and self._delay.get('revision') == home_revision) else None
        return {'nodes': self.model.proxy_names() if self.model else [],
                'revision': revision, 'snapshot': self._loaded_snapshot_sha,
                'homeFront': front, 'homeRevision': home_revision,
                'homeDelay': dict(home, node=front) if home else None,
                'ruleTargets': list(dict.fromkeys(self._atlas_dialers().values())),
                'flows': sample[3] if fresh else None}

    def _atlas_identify(self, route, source_port, domain=None):
        # Check this precise, still-open CONNECT in the current instance. No IP comparison.
        if domain is None:
            domain = dashboard_probe.IP_HOST
        with self._lock:
            if not route or route != self._dashboard_route(self._group_rows()):
                return False
            homes = self._atlas_dialers()
            if not homes:
                return False
            for item in self.api.connections().get('connections') or []:
                meta = item.get('metadata') or {}
                if (meta.get('sourceIP') == '127.0.0.1'
                        and str(meta.get('sourcePort')) == str(source_port)
                        and meta.get('host') == domain
                        and str(meta.get('destinationPort')) == '443'
                        and str(meta.get('inboundPort')) == str(route[0])):
                    for n in item.get('chains') or []:
                        if n in homes:
                            return homes[n]
        return False

    def state(self):
        with self._lock:
            delays, delay_run = self._delay_state()
            source = None
            if self.snapshot is not None:
                entry = self._active_entry()
                source = {'path': self.snapshot.source,
                          'name': entry['name'] if entry is not None else Path(self.snapshot.source).name,
                          'sha256': self.snapshot.sha256,
                          'size': self.snapshot.size}
                if entry is not None:
                    source.update({
                        'id': entry['id'], 'kind': entry['kind'],
                        'display': entry['display'],
                    })
                    if entry['kind'] == 'local':
                        source['localPath'] = entry['source']
            active_entry = self._active_entry()
            active_usage = self._usage_copy(active_entry)
            port = self.host.port if (self.connected and self.host is not None) else 0
            pid = self.host.pid if (self.connected and self.host is not None) else 0
            groups = self._group_rows()
            self._diag.log.snapshot(self, groups)
            if self.connected:
                message = '已连接本机代理端口 127.0.0.1:{}（仅本机回环）。'.format(port)
            elif self.status == 'error':
                message = self.error or '操作失败。'
            elif self.status == 'imported':
                message = '配置已就绪，尚未连接。'
            else:
                message = '尚未选择订阅。'
            return {
                'error': self.error,
                'notice': self.notice,
                'status': self.status,
                'message': message,
                'connected': bool(self.connected),
                'port': port,
                'hostPort': port,
                'pid': pid,
                'address': '127.0.0.1:{}'.format(port) if self.connected else '',
                'coreVersion': self.expected_version,
                'betaVersion': PACKAGE_VERSION,
                'supportsNodeLinks': callable(config_model.subscription_links.unpack),
                'supportsSubscriptionTitles': callable(subscription_fetch.subscription_title),
                'hasBundledRoots': bool(https_trust.BUNDLED_ROOTS),
                'supportsTun': tun_bridge.available(),
                'tunActive': bool(self._tun and self._tun.running and self.connected),
                'tunPath': ('IPv4 + IPv6' if self._tun.dual is True else 'IPv4')
                           if self._tun and self._tun.running and self.connected else '',
                'source': source,
                'groups': groups,
                'atlas': self._atlas_state(groups),
                'diagnostics': self._diag.state(),
                'dashboard': self._dashboard.snapshot(self._dashboard_route(groups)),
                'delays': delays,
                'delayRun': delay_run,
                'mode': self.mode,
                'modeLabel': subscription_policy.MODE_LABELS.get(self.mode, self.mode),
                'front': self._effective_front(),
                'pickedGroup': self._picked_group(self.source_key),
                'ruleDigest': self._rule_digest,
                'activeId': self.active_id or '',
                'subscriptions': self._subscriptions_state(),
                'usage': active_usage,
                'usageText': subscription_vault.usage_summary(active_usage),
                'traffic': self._traffic_copy(),
                'systemProxy': self._proxy_state(),
                'residential': self._residential_state(),
                'apps': self._residential_app_public(),
                'firefox': self._firefox_state(),
                'cleanup': {
                    'status': ('error' if self._firefox_cleanup_error else
                               ('ok' if self._firefox_cleanup_result is not None else 'idle')),
                    'message': self._firefox_cleanup_error,
                    'last': copy.deepcopy(self._firefox_cleanup_result),
                },
                'migration': self._migration_public(),
                'recovery': self._recovery_state(),
            }

    def _error_result(self, message):
        with self._lock:
            self.error = _safe_text(message) or '操作未完成。'
            if not self.connected and self.model is None:
                self.status = 'error'
            return self.state()

    # ------------------------------------------------------------- core health
    def _replace_builder(self, builder):
        previous = self._active_builder
        self._active_builder = builder
        if previous is not builder:
            self._diag.cancel()
        if previous is not builder and getattr(previous, 'xray', None):
            previous.xray.stop()

    def _check_core(self, *, controller_lost=False):
        """Detect an abnormal core exit before reporting any connected state."""
        if self._delay_host is not None and self._delay['active'] and not self._delay_host.running:
            self._cancel_delays_locked()
            self.notice = ''
            self.error = '临时测速内核意外退出，已取消本次测速。'
        host = self.host
        if host is None:
            return
        if controller_lost and hasattr(host, 'wait'):
            # During Windows process teardown the listener can disappear just
            # before the process handle becomes signalled. Preserve its exit code.
            try:
                host.wait(timeout=0.35)
            except (subprocess.TimeoutExpired, core_host.CoreError, OSError):
                pass
        try:
            alive = bool(host.running)
        except Exception:
            alive = False
        home = getattr(self._active_builder, 'xray', None)
        if alive and home and not home.running:
            self._fail_closed('Xray 住宅内核意外停止，已断开。请检查内核后重新连接。')
            return
        if alive and self._tun is not None and not self._tun.running:
            self._fail_closed('TUN 意外停止或网络出口变化，已断开。请检查路由后重新连接。')
            return
        if alive:
            return
        tun_failure = self._stop_tun_locked()
        if self._proxy_pending is not None:
            self._proxy_pending = None
            self._proxy_status = 'failed'
            self._proxy_message = '内核已退出，接管确认已取消。'
        code = None
        try:
            code = host.poll()
        except Exception:
            pass
        self._cancel_delays_locked()
        try:
            host.stop()
        except Exception:
            pass
        self.host = None
        self.api = None
        self.config_session = None
        self.active_result = None
        self.live_groups = None
        self.connected = False
        self._residential_active = False
        self._replace_builder(None)
        self._revoke_firefox_locked()
        self._firefox_ctx = None
        self.status = 'error'
        self.notice = ''
        if code is None:
            message = '内核已异常退出，连接已断开。'
        else:
            message = '内核已异常退出（退出码 {}），连接已断开。'.format(code)
        if self._proxy_applied or self._proxy_needs_restore:
            outcome = self._restore_system_proxy_locked('core_exit')
            if outcome == 'ok':
                message += ' 系统代理已恢复或按外部值保留。'
            else:
                message += ' 系统代理恢复未确认，请使用「修复系统代理」。'
        if tun_failure:
            message += tun_failure
            self._journal_write('restore_pending', 'core_exit', error=message)
        elif not (self._proxy_repair_required or self._proxy_needs_restore
                  or self._proxy_record_error):
            self._journal_clear()
        self.error = message

    def _describe_error(self, exc):
        if isinstance(exc, (Problem, tun_bridge.TunError, config_model.ConfigError,
                            subscription_fetch.FetchError,
                            subscription_vault.VaultError)):
            return str(exc)
        if isinstance(exc, core_host.PortInUse):
            port = exc.info.get('port')
            if port:
                return '本机端口 {} 已被占用，无法监听。请更换端口后重试。'.format(port)
            return '本机端口已被占用，无法监听。请更换端口后重试。'
        if isinstance(exc, core_host.CoreExited):
            return '内核启动后异常退出（退出码 {}）。'.format(exc.returncode)
        if isinstance(exc, core_host.CoreError):
            return str(exc) or '内核操作失败。'
        if isinstance(exc, (core_api.ControllerError, subscriptions.config_model.ConfigError)):
            return str(exc) or '控制接口操作失败。'
        return '操作未完成，请检查本机端口和配置后重试。'

    # ------------------------------------------------------------- lifecycle
    def _sample_traffic_locked(self):
        self._next_traffic = time.monotonic() + 2.0
        api = self.api
        if api is None:
            return
        self._atlas_sample = None
        connections = getattr(api, 'connections', None)
        if callable(connections):
            try:
                data = connections()
                if isinstance(data, dict):
                    if self.model is not None:
                        profile = self.residential_config.get('profile') if self._residential_active else None
                        endpoint = (profile['server'], profile['port']) if profile else None
                        home = getattr(self._active_builder, 'xray', None)
                        flows = dashboard_probe.flow_summary(
                            data, set(self.model.proxy_names()), self._atlas_dialers(), endpoint,
                            home.upstream if home else None)
                        self._atlas_sample = (time.monotonic() + 6,
                                              self._dashboard_route(self._group_rows()),
                                              id(self._active_builder), flows)
                    up = data.get('uploadTotal')
                    down = data.get('downloadTotal')
                    if (isinstance(up, (int, float)) and not isinstance(up, bool)
                            and isinstance(down, (int, float)) and not isinstance(down, bool)):
                        upload, download = int(up), int(down)
                        self._traffic['session'] = {
                            'known': True, 'upload': upload, 'download': download,
                            'total': upload + download,
                        }
            except Exception:
                pass
        traffic = getattr(api, 'traffic', None)
        if callable(traffic):
            try:
                try:
                    sample = traffic(timeout=1.5)
                except TypeError:
                    sample = traffic()
                if isinstance(sample, dict) and all(
                        isinstance(sample.get(key), (int, float))
                        and not isinstance(sample.get(key), bool)
                        for key in ('up', 'down', 'upTotal', 'downTotal')):
                    self._traffic['realtime'] = {
                        'known': True,
                        'up': sample['up'], 'down': sample['down'],
                        'upTotal': sample['upTotal'], 'downTotal': sample['downTotal'],
                    }
            except Exception:
                pass

    def read(self):
        with self._lock:
            self._check_core()
            if self._firefox_record() is not None:
                if self._firefox_gate is None or not self._firefox_gate.running:
                    self._ensure_firefox_gate_locked()
            if self.connected:
                now = time.monotonic()
                if ((self._residential_active or self._delay.get('speed') or not self._delay.get('active'))
                        and now >= self._next_readback):
                    try:
                        # Auto groups may change without any UI action.
                        groups = self.api.groups()
                        subscriptions._verify_groups(self.model, groups)
                        if self._residential_active:
                            self._active_builder.validate_live_chain(
                                self.model, groups, self.api.proxies())
                        if self._firefox_ctx is not None:
                            record = self._firefox_record()
                            gate = self._firefox_gate
                            ctx = self._firefox_ctx
                            if (not isinstance(record, dict)
                                    or not self._firefox_matches_record(record)
                                    or gate is None or not gate.running
                                    or self._firefox_cleanup_error):
                                self._revoke_firefox_locked()
                                if isinstance(record, dict) and self._firefox_matches_record(record):
                                    self._firefox_gate_error = (
                                        'Firefox 专用入口链路核验失败，已阻断。')
                            elif (gate.pinned != ctx.get('entry')
                                  or not firefox_gate.verify_context(ctx)):
                                # Transient gate loss or route change: try one
                                # fresh verified arm; otherwise stay blocked.
                                if self._rearm_firefox_ctx_locked(ctx):
                                    self._firefox_gate_error = ''
                                else:
                                    self._revoke_firefox_locked()
                                    self._firefox_gate_error = (
                                        'Firefox 专用入口链路核验失败，已阻断。')
                        self.live_groups = groups
                        self._next_readback = time.monotonic() + 2.0
                    except Exception as exc:
                        detail = (str(exc) if (self._residential_active
                                  and isinstance(exc, config_model.ConfigError)
                                  and exc.code == 'readback') else '')
                        self._check_core(controller_lost=True)
                        if self.connected:
                            result = self.disconnect()
                            if not result.get('connected'):
                                self.status = 'error'
                                self.error = (
                                    ('住宅链路未通过核验，已断开本机端口：' + detail)
                                    if detail else
                                    (self.error or '无法确认内核策略组，已断开本机端口。'))
                                self.notice = ''
                if (self.connected and (self._delay.get('speed') or not self._delay.get('active'))
                        and time.monotonic() >= self._next_traffic):
                    self._sample_traffic_locked()
                if (self.connected and self._proxy_applied
                        and time.monotonic() >= self._next_proxy_check):
                    self._check_proxy_read_locked()
            return self.state()

    # ------------------------------------------------------ subscription storage
    def _require_registry(self):
        if self.registry_error:
            raise Problem(self.registry_error)
        if not isinstance(self.registry, dict):
            self.registry = self.vault.empty()
        return self.registry

    def _next_ident(self, registry):
        existing = {item['id'] for item in registry.get('subscriptions', [])}
        for _ in range(20):
            ident = subscription_vault.new_id()
            if ident not in existing:
                return ident
        raise Problem('无法生成订阅标识。')

    @staticmethod
    def _revision(entry):
        providers = {name: item['sha256'] for name, item in entry['providers'].items()}
        return subscription_policy.rules_digest([entry['snapshot_sha256'], providers])

    def _write_snapshot_blob(self, ident, raw):
        digest = subscription_vault.sha256_hex(raw)
        # Never reuse a committed path. A failed registry write deletes the
        # staged files, including when the refreshed content is identical.
        rel = 'snapshots/{}-{}.bin'.format(ident, subscription_vault.new_id())
        try:
            self.vault.write_blob(rel, raw, subscription_vault.SNAPSHOT_DIR)
        except Exception:
            raise Problem('无法保存加密订阅快照。') from None
        return rel, digest, len(raw)

    def _write_provider_blobs(self, ident, updates):
        providers = {}
        written = []
        stamp = subscription_vault.now_iso()
        try:
            for name, update in updates.items():
                data = update['data']
                digest = subscription_vault.sha256_hex(data)
                rel = 'providers/' + subscription_vault.provider_blob_name(
                    ident, name, digest)
                self.vault.write_blob(rel, data, subscription_vault.PROVIDER_DIR)
                written.append(rel)
                providers[name] = {
                    'urlHash': update['urlHash'], 'file': rel,
                    'sha256': digest, 'fetchedAt': stamp,
                }
        except Exception:
            for rel in written:
                self.vault.delete_blob(rel)
            raise Problem('无法保存加密提供器缓存。') from None
        return providers, written

    def _save_registry_or_cleanup(self, new_registry, new_blobs):
        try:
            self.vault.save(new_registry)
        except Exception:
            for rel in new_blobs:
                self.vault.delete_blob(rel)
            raise Problem('无法保存本地订阅存储。') from None
        self.registry = new_registry

    def _cleanup_replaced(self, old_entry, new_entry):
        if not isinstance(old_entry, dict):
            return
        keep = set()
        if isinstance(new_entry, dict):
            keep.add(new_entry.get('snapshot_file'))
            previous = new_entry.get('previous') or {}
            keep.add(previous.get('snapshot_file'))
            keep.update(p['file'] for p in previous.get('providers', {}).values())
            for item in (new_entry.get('providers') or {}).values():
                if isinstance(item, dict):
                    keep.add(item.get('file'))
        old_rels = [old_entry.get('snapshot_file')]
        for item in (old_entry.get('providers') or {}).values():
            if isinstance(item, dict):
                old_rels.append(item.get('file'))
        for rel in old_rels:
            if rel and rel not in keep:
                self.vault.delete_blob(rel)

    def _finish_refresh(self, accepted):
        """Keep one last-good encrypted version until actual core confirmation."""
        current = self._active_entry()
        if not current or not current.get('previous'):
            return
        registry = copy.deepcopy(self.registry)
        target = self._entry_from(registry, self.active_id)
        previous = target.pop('previous')
        retired = previous
        if not accepted:
            retired = current
            if not target.get('auto_name'):
                previous['name'] = target['name']
                previous['auto_name'] = False
            previous['refresh_status'] = 'error'
            previous['refresh_error'] = '内核未确认刷新内容，已保留上次快照。'
            target.clear()
            target.update(previous)
        self._save_registry_or_cleanup(registry, [])
        if not accepted:
            self._loaded_snapshot_sha = ''
            self._sync_active_snapshot()
        self._cleanup_replaced(retired, target)

    @staticmethod
    def _precheck_snapshot_structure(raw):
        parsed = config_model.subscription_sections(config_model.parse_source(raw))
        if isinstance(parsed, dict) and parsed.get('rule-providers'):
            raw_rules = parsed.get('rule-providers')
            first = next(iter(raw_rules)) if isinstance(raw_rules, dict) and raw_rules else '规则'
            raise config_model.ProviderCacheMissing(
                '缺少必需的本地规则提供器缓存；本轮不联网获取。',
                field='$.rule-providers.' + str(first))
        return parsed

    def _fetch_provider_resources(self, parsed):
        requests = subscription_vault.provider_requests(parsed)
        payloads = {}
        updates = {}
        if len(requests) > 32:
            raise Problem('单份订阅的远程提供器超过 32 个。')
        total = 0
        for name, url in requests:
            try:
                result = self.fetcher.fetch(url)
            except subscription_fetch.FetchError as exc:
                raise Problem('提供器获取失败：{}'.format(exc)) from None
            except Exception:
                raise Problem('提供器获取失败。') from None
            total += len(result.data)
            if total > config_model.MAX_SOURCE_BYTES:
                raise Problem('提供器内容合计超过 4 MiB。')
            try:
                payload = subscription_vault.extract_provider_proxies(
                    result.data, field='$.proxy-providers.' + name + '.payload')
            except Exception as exc:
                raise Problem('提供器内容无效：{}'.format(
                    self._describe_error(exc))) from None
            payloads[name] = payload
            updates[name] = {
                'data': result.data,
                'urlHash': subscription_vault.provider_url_hash(url),
                'payload': payload,
            }
        return payloads, updates

    def _prepare_new_remote(self, raw):
        parsed = self._precheck_snapshot_structure(raw)
        payloads, updates = self._fetch_provider_resources(parsed)
        prepared = subscription_vault.prepare_parsed_with_payloads(parsed, payloads)
        return config_model.normalize(prepared, allow_geo=True), updates

    def import_local(self, source):
        with self._lock:
            self._check_core()
            if self.connected:
                self.error = '已连接本机代理端口，请先断开后再导入配置。'
                return self.state()
            if isinstance(source, os.PathLike):
                source = str(source)
            text = _safe_text(source, 4096)
            if not text:
                self.error = '请选择本地 Clash Meta YAML 文件。'
                if self.model is None:
                    self.status = 'error'
                return self.state()
            if re.match(r'^[A-Za-z][A-Za-z0-9+.-]*://', text):
                self.error = '远程订阅来源请使用 HTTPS 添加（用户手动触发）；本地导入未发起网络请求。'
                if self.model is None:
                    self.status = 'error'
                return self.state()
            try:
                registry = self._require_registry()
                raw = subscriptions.read_snapshot(text).data
                canonical = subscription_vault.local_identity(text)
                identity = subscription_vault.source_identity('local', canonical)
                existing = None
                for item in registry.get('subscriptions', []):
                    if item.get('kind') == 'local' and item.get('source_hash') == identity:
                        existing = item
                        break
                cache_entry = existing if existing is not None else {'providers': {}}
                prepared = subscription_vault.prepare_parsed_from_cache(
                    raw, cache_entry, self.vault)
                model = config_model.normalize_subscription(prepared)
            except Exception as exc:
                self.error = self._describe_error(exc)
                if self.model is None:
                    self.status = 'error'
                return self.state()
            stamp = subscription_vault.now_iso()
            if existing is not None:
                ident = existing['id']
            else:
                if len(registry.get('subscriptions', [])) >= subscription_vault.MAX_SUBSCRIPTIONS:
                    self.error = '订阅数量超过限制。'
                    return self.state()
                ident = self._next_ident(registry)
            try:
                rel, digest, size = self._write_snapshot_blob(ident, raw)
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            new_registry = copy.deepcopy(registry)
            new_entry = copy.deepcopy(existing) if existing is not None else {
                'id': ident, 'name': subscription_vault.default_display('local', canonical),
                'kind': 'local', 'source': canonical,
                'display': subscription_vault.default_display('local', canonical),
                'source_hash': identity, 'usage': subscription_fetch.unknown_usage(),
                'etag': '', 'last_modified': '', 'providers': {},
            }
            new_entry.update({
                'snapshot_file': rel, 'snapshot_sha256': digest, 'snapshot_size': size,
                'updated_at': stamp, 'last_attempt_at': stamp,
                'refresh_status': 'ok', 'refresh_error': '',
            })
            subs = [item for item in new_registry['subscriptions']
                    if item.get('id') != ident]
            subs.append(new_entry)
            new_registry['subscriptions'] = subs
            new_registry['active_id'] = ident
            try:
                self._save_registry_or_cleanup(new_registry, [rel])
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            self._cleanup_replaced(existing, new_entry)
            self.active_id = ident
            self.model = model
            self._loaded_snapshot_sha = self._revision(new_entry)
            self.snapshot = subscriptions.RawSnapshot(canonical, raw, digest)
            self.source_key = ident
            self._memory = self.store.load()
            sources = self._memory['sources']
            legacy_key = source_key_for(canonical)
            if legacy_key in sources and ident not in sources:
                sources[ident] = sources.pop(legacy_key)
                self._save_memory()
            self.live_groups = None
            self.active_result = None
            self.config_session = None
            self.status = 'imported'
            self.error = ''
            self._rule_digest = ''
            self._cancel_delays_locked()
            self._clear_delay_results_locked()
            self._traffic = self._empty_traffic()
            self._next_traffic = 0.0
            self.notice = '已导入并激活本地配置：{}（{} 个策略组）。'.format(
                new_entry['name'], len(self.model.proxy_groups))
            return self.state()

    def _initial_selections_for(self, model, key, include_defaults=False):
        if model is None:
            return {}
        remembered = self._remembered_for(key)
        selections = {}
        for group in model.proxy_groups:
            if str(group.get('type', '')).lower() != 'select':
                continue
            name = group['name']
            members = model.expected_group_members(group)
            node = remembered.get(name)
            if isinstance(node, str) and node in members:
                selections[name] = node
            elif include_defaults and members:
                preferred = next((member for member in members
                                  if member not in ('DIRECT', 'REJECT', 'PASS',
                                                    'COMPATIBLE')),
                                 members[0])
                selections[name] = preferred
        return selections

    def _initial_selections(self):
        return self._initial_selections_for(self.model, self.source_key)

    def _apply_with_memory(self, session, builder_factory=None, base_model=None,
                           key=None, include_defaults=False, persist_config=None,
                           required_selection=None):
        base = base_model if base_model is not None else self.model
        key = self.source_key if key is None else key
        selections = self._initial_selections_for(base, key, include_defaults)
        picked = self._picked_group(key)
        if (not required_selection and picked in selections and
                (self.residential_config.get('enabled') or self.mode == 'global')):
            required_selection = {picked: selections[picked]}
        definitions = base.groups()
        filtered_keys = ('filter', 'exclude-filter', 'exclude-type')
        unfiltered = {name: node for name, node in selections.items()
                      if not any(definitions[name].get(key) for key in filtered_keys)}
        attempts = []
        for candidate in (selections, unfiltered, {}):
            if required_selection:
                candidate = {**candidate, **required_selection}
            if candidate not in attempts:
                attempts.append(candidate)
        old_ctx = self._copy_firefox_ctx(self._firefox_ctx)
        old_paths = self._process_paths_for_config(self.residential_config)
        old_entry = copy.deepcopy(old_ctx.get('entry')) if old_ctx else None
        old_cleanup_error = self._firefox_cleanup_error
        journal_host = self.host if self.host is not None else session.host
        if not self._journal_write('applying', 'policy', host=journal_host):
            raise Problem('无法记录事务状态，未应用策略。')
        self._revoke_firefox_locked()
        pending_armed = [None]
        last_error = None
        try:
            for index, candidate in enumerate(attempts):
                builder = builder_factory() if builder_factory is not None else None
                pending_armed[0] = None
                try:
                    def verify(result):
                        result.groups = self._verify_connected(
                            session.host, session.api, result, base)
                        if builder is not None:
                            builder.validate_live_chain(base, result.groups,
                                                        session.api.proxies())
                        new_apps = getattr(builder, '_validated_apps', None)
                        new_paths = self._process_paths_for_config({'apps': new_apps or []})
                        affected = set(old_paths) | set(new_paths)
                        entries = [old_entry] if old_entry else []
                        if self.connected and (affected or entries or self.residential_config.get('enabled')):
                            try:
                                summary = firefox_gate.close_connections(
                                    session.api, sorted(affected), entries)
                            except firefox_gate.CleanupError as exc:
                                raise config_model.ConfigError(
                                    str(exc), field='$', code='cleanup') from None
                            if summary.get('targets') or summary.get('failed'):
                                self._firefox_cleanup_result = summary
                        if builder is not None and getattr(builder, 'firefox_listener', None):
                            record = (persist_config.get('firefox') if persist_config is not None
                                      else self._firefox_record())
                            if not isinstance(record, dict):
                                raise config_model.ConfigError(
                                    '缺少 Firefox 个人配置绑定记录。',
                                    field='$.residential.firefox', code='readback')
                            if not self._firefox_matches_record(record):
                                raise config_model.ConfigError(
                                    'Firefox 个人配置已变化或文件不可用，不能确认专用入口。',
                                    field='$.residential.firefox', code='readback')
                            gate = self._firefox_gate
                            if (gate is None or not gate.running
                                    or gate.port != record.get('port')):
                                raise config_model.ConfigError(
                                    'Firefox 专用入口未监听，不能确认专用入口。',
                                    field='$.residential.firefox', code='readback')
                            entry = copy.deepcopy(builder.firefox_listener)
                            call = firefox_gate.make_control_call(
                                session.host, session.api,
                                lambda: self._firefox_matches_record(record))
                            tag_pattern = ('^' + re.escape(
                                residential_policy.FRONT_EXIT_NAME) + '$')
                            try:
                                gate.arm(entry, call, tag_pattern)
                            except Exception:
                                raise config_model.ConfigError(
                                    'Firefox 专用入口授权核验失败。',
                                    field='$.residential.firefox', code='readback') from None
                            self._firefox_gate_error = ''
                            pending_armed[0] = {
                                'entry': entry, 'call': call,
                                'tag_pattern': tag_pattern,
                                'host': session.host, 'api': session.api,
                                'port': record.get('port'),
                            }
                        # Save after verification while the previous kernel
                        # configuration is still available for rollback.
                        if persist_config is not None:
                            try:
                                self.residential_store.save(persist_config)
                            except residential_policy.StoreError as exc:
                                raise Problem('加密住宅配置保存失败。') from exc
                    try:
                        result = session.apply(base, selections=dict(candidate),
                                               verify=verify, policy=builder)
                    except Exception:
                        if getattr(builder, 'xray', None):
                            builder.xray.stop()
                        raise
                    self._replace_builder(builder)
                    self._firefox_ctx = (self._copy_firefox_ctx(pending_armed[0])
                                         if pending_armed[0] is not None else None)
                    self._firefox_cleanup_error = ''
                    self._journal_write('connected', 'policy', host=journal_host)
                    return result
                except config_model.ConfigError as exc:
                    last_error = exc
                    if exc.code != 'selection' or index + 1 >= len(attempts):
                        raise
            raise last_error
        except Exception as exc:
            self._revoke_firefox_locked()
            code = getattr(exc, 'code', '')
            if code == 'cleanup':
                self._firefox_cleanup_error = str(exc)
                # Keep the last verified context for reporting/next cleanup,
                # but it is unarmed and not claimed as protected.
                self._firefox_ctx = old_ctx
                self._firefox_cleanup_result = {
                    'status': 'error', 'message': str(exc),
                }
                if journal_host is not None:
                    self._journal_write('applying', 'policy', host=journal_host,
                                        error=str(exc))
            elif code == 'rollback':
                self._firefox_cleanup_error = old_cleanup_error
                self._firefox_ctx = None
                if journal_host is not None:
                    self._journal_write('applying', 'policy', host=journal_host,
                                        error=str(exc))
            else:
                self._firefox_cleanup_error = old_cleanup_error
                if old_ctx is not None and self.connected and self.host is not None:
                    if not self._rearm_firefox_ctx_locked(old_ctx):
                        self._firefox_ctx = None
                else:
                    self._firefox_ctx = old_ctx if self.connected else None
                if self.connected and journal_host is not None:
                    self._journal_write('connected', 'policy', host=journal_host,
                                        error=str(exc))
            raise

    def _verify_connected(self, host, api, result, model=None):
        target_model = self.model if model is None else model
        settings = api.configs()
        if (settings.get('mode') != 'rule'
                or settings.get('mixed-port') != host.port
                or settings.get('bind-address') != '127.0.0.1'
                or settings.get('allow-lan') is not False):
            raise Problem('内核配置回读不一致，未确认连接。')
        tun = settings.get('tun')
        expected = getattr(host, 'tun_policy', None)
        if isinstance(expected, dict) and expected:
            core_api.CoreAPI.verify_tun(settings, expected)
        elif isinstance(tun, dict) and tun.get('enable'):
            raise Problem('内核意外启用了 TUN，已拒绝此连接。')
        if not isinstance(result.groups, dict):
            raise Problem('内核策略组回读缺失，未确认连接。')
        groups = api.groups()
        subscriptions._verify_groups(target_model, groups)
        for group in target_model.proxy_groups:
            name = group['name']
            item = groups.get(name)
            expected_now = result.groups.get(name, {}).get('now')
            if group['type'].lower() == 'select' and item.get('now') != expected_now:
                raise Problem('内核节点选择回读不一致，未确认连接。')
        return groups

    def _update_digest(self, rules):
        try:
            self._rule_digest = subscription_policy.rules_digest(rules)
        except Exception:
            self._rule_digest = ''

    def _fail_closed(self, message, *, tun_failure=''):
        tun_failure = tun_failure or self._stop_tun_locked()
        message += tun_failure
        self._proxy_pending = None
        self._cancel_delays_locked()
        proxy_note = ''
        proxy_resolved = True
        if self._proxy_applied or self._proxy_needs_restore:
            outcome = self._restore_system_proxy_locked('fail_closed')
            if outcome == 'ok':
                proxy_note = ' 系统代理已恢复或按外部值保留。'
            else:
                proxy_resolved = False
                proxy_note = ' 系统代理恢复未确认，请使用「修复系统代理」。'
        if not tun_failure and proxy_resolved and not (self._proxy_repair_required or self._proxy_needs_restore
                                   or self._proxy_record_error):
            self._journal_clear()
        else:
            self._journal_write('restore_pending', 'fail_closed',
                                error=_safe_text(message, 200))
        host = self.host
        self.host = None
        self.api = None
        self.config_session = None
        self.active_result = None
        self.live_groups = None
        self.connected = False
        self._residential_active = False
        self._replace_builder(None)
        self._revoke_firefox_locked()
        self._firefox_ctx = None
        self._rule_digest = ''
        self._front_in_use = ''
        self._traffic = self._empty_traffic()
        self._next_traffic = 0.0
        if host is not None:
            try:
                host.stop()
            except Exception:
                pass
        self.status = 'error'
        self.notice = ''
        self.error = (_safe_text(message, 500) or '连接状态无法确认，已断开本机端口。') + proxy_note
        return self.state()

    def _remember_confirmed(self, groups, picked=None):
        if self.model is None or self.source_key is None or not isinstance(groups, dict):
            return
        chosen = {}
        for group in self._manual_groups():
            name = group['name']
            item = groups.get(name)
            if isinstance(item, dict) and item.get('now') in (item.get('all') or []):
                chosen[name] = item['now']
        sources = self._memory.setdefault('sources', {})
        entry = sources.setdefault(self.source_key, {'groups': {}})
        entry['groups'] = chosen
        if picked:
            entry['picked'] = picked
            self._memory.get('fronts', {}).pop(self.source_key, None)
        elif picked == '':
            entry.pop('picked', None)
        if not self._save_memory():
            self.error = '选择已生效，但本地选择记忆保存失败。'

    def _parse_port(self, value):
        if value is None or value == '':
            return 0
        if isinstance(value, bool):
            raise Problem('端口应为 1 到 65535 之间的整数，或留空自动选择。')
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return 0
            if not re.fullmatch(r'[0-9]{1,5}', text):
                raise Problem('端口应为 1 到 65535 之间的整数，或留空自动选择。')
            value = int(text)
        if not isinstance(value, int) or not 0 <= value <= 65535:
            raise Problem('端口应为 1 到 65535 之间的整数，或留空自动选择。')
        return value

    # ---------------------------------------------------------- system proxy
    def _save_proxy_record_locked(self, record):
        self.proxy_ctl.save_record(record)
        self._proxy_record = record
        return record

    def _clear_proxy_record_locked(self):
        self.proxy_ctl.clear_record()
        self._proxy_record = None

    def _finish_proxy_restore_locked(self, record):
        try:
            self._clear_proxy_record_locked()
            return True
        except system_proxy.SystemProxyError as exc:
            record['phase'] = 'restored'
            record['last_error'] = str(exc)
            try:
                self._save_proxy_record_locked(record)
            except system_proxy.SystemProxyError:
                pass
            return False

    def _stop_core_only_locked(self, *, status='error', error=''):
        error += self._stop_tun_locked()
        self._proxy_pending = None
        self._cancel_delays_locked()
        self._clear_delay_results_locked()
        self._delay_epoch += 1
        host = self.host
        self.host = None
        self.api = None
        self.config_session = None
        self.active_result = None
        self.live_groups = None
        self.connected = False
        self._residential_active = False
        self._replace_builder(None)
        self._rule_digest = ''
        self._front_in_use = ''
        self._traffic = self._empty_traffic()
        self._next_traffic = 0.0
        cleanup = ''
        if host is not None:
            try:
                host.stop()
            except Exception as exc:
                cleanup = '；' + self._describe_error(exc)
        self.status = status
        self.error = _safe_text((error or '') + cleanup, 600)
        self.notice = ''
        return self.state()

    def _rollback_proxy_locked(self, record, original):
        try:
            current = self.proxy_ctl.query()
            if system_proxy.same_exact(current, original):
                self._proxy_needs_restore = False
                return True
            if not (system_proxy.matches_planned(record['planned'], current)
                    or system_proxy.owned_partial(record, current)):
                raise system_proxy.SystemProxyFailed('接管期间代理值已变化，未覆盖。')
            record['partial'] = system_proxy.owned_partial(record, current)
            self.proxy_ctl.write(original, expected=current)
            self.proxy_ctl.notify()
            back = self.proxy_ctl.query()
            record['actual'] = back
            if system_proxy.same_exact(back, original):
                self._proxy_needs_restore = False
                return True
            record['phase'] = 'failed'
            record['last_error'] = record.get('last_error') or '恢复原值回读不一致。'
        except system_proxy.SystemProxyError as exc:
            record['phase'] = 'failed'
            record['last_error'] = str(exc)
            try:
                record['actual'] = self.proxy_ctl.query()
            except system_proxy.SystemProxyError:
                pass
        try:
            self._save_proxy_record_locked(record)
        except system_proxy.SystemProxyError:
            pass
        self._proxy_needs_restore = True
        return False

    def _require_live_proxy_target(self, record):
        host = self.host
        try:
            if (not host or not host.running or host.instance_id != record['instance_id']
                    or host.pid != record['pid'] or host.port != record['port']):
                raise ValueError()
            if isinstance(host, core_host.CoreHost) and (
                    core_host._loopback_listener_pid(host.port) != host.pid):
                raise ValueError()
            settings = self.api.configs()
            if (settings.get('mixed-port') != host.port or settings.get('allow-lan') is not False
                    or settings.get('bind-address') != '127.0.0.1' or settings.get('mode') != 'rule'
                    or (settings.get('tun') or {}).get('enable')):
                raise ValueError()
        except Exception:
            raise system_proxy.SystemProxyFailed('无法确认自有内核及本机端口归属。') from None

    def _request_system_proxy_locked(self, pending=None, *, switching=False, apply_if_idle=False):
        switching = switching or bool(pending and pending.get('switching'))

        def reject(message):
            if switching:
                self.error = message
                self.notice = ''
                self._proxy_pending = None
            else:
                self._stop_core_only_locked(status='error', error=message)
            return False

        if self.host is None or not self.connected:
            self._proxy_error = '本机代理端口尚未就绪，未修改系统代理。'
            return False
        try:
            original = self.proxy_ctl.query()
        except system_proxy.SystemProxyError as exc:
            self._proxy_status = 'failed'
            self._proxy_error = str(exc)
            self._proxy_message = ''
            return reject('无法接管系统代理：' + str(exc))
        if not (original.get('supported', True) and original.get('available', True)):
            reason = _safe_text(original.get('reason') or '', 200) or (
                '当前系统不支持当前用户默认 LAN 系统代理。')
            self._proxy_existing = system_proxy.describe(original)
            self._proxy_original_summary = self._proxy_existing
            self._proxy_status = 'unsupported'
            self._proxy_error = reason
            self._proxy_message = '无法接管系统代理：' + reason
            return reject(self._proxy_message)
        self._proxy_existing = system_proxy.describe(original)
        self._proxy_original_summary = self._proxy_existing
        if original.get('restricted'):
            reason = _safe_text(original.get('reason') or '', 200) or (
                '组织或策略限制，未修改系统代理。')
            self._proxy_status = 'restricted'
            self._proxy_error = reason
            self._proxy_message = '无法接管系统代理：' + reason
            return reject(self._proxy_message)
        if pending is None:
            # An explicit UI choice can activate an idle LAN proxy immediately.
            # Stored addresses alone do not mean the corresponding switch is on.
            flags = original['flags']
            confirm = (apply_if_idle is True and flags['present']
                       and flags['value'] in (system_proxy.PROXY_TYPE_DIRECT,
                                              system_proxy.PROXY_TYPE_AUTO_DETECT,
                                              system_proxy.PROXY_TYPE_DIRECT | system_proxy.PROXY_TYPE_AUTO_DETECT)
                       and not original['fields']['proxy_enable']['value'])
        else:
            confirm = (pending['port'] == self.host.port
                       and pending['pid'] == self.host.pid
                       and pending['instance_id'] == self.host.instance_id
                       and system_proxy.same_exact(pending['original'], original))
        if not confirm:
            self._proxy_pending = {'port': self.host.port, 'pid': self.host.pid, 'switching': switching,
                                   'instance_id': self.host.instance_id, 'original': original}
            self._proxy_external = False
            self._proxy_planned_port = self.host.port
            self._proxy_status = 'confirm'
            self._proxy_applied = False
            self._proxy_takeover = 'local'
            self._proxy_error = ''
            self._proxy_message = (
                '准备将当前用户默认 LAN 系统代理设置为 127.0.0.1:{}（原状态：{}）。'
                '确认后才会写入；取消不改动系统设置。').format(
                    self.host.port, self._proxy_existing)
            if pending is not None:
                self._proxy_message = '确认期间设置已变化，请重新核对。' + self._proxy_message
            self.notice = self._proxy_message
            return True
        port = self.host.port
        try:
            planned = system_proxy.planned_snapshot(original, port)
        except ValueError:
            self._proxy_error = '本机端口无效或代理例外列表过长，未修改系统代理。'
            self._proxy_status = 'failed'
            return reject(self._proxy_error)
        if self._tun is not None and not self._leave_tun_locked():
            return False
        record = {
            'version': system_proxy.RECORD_VERSION,
            'phase': 'applying', 'instance_id': self.host.instance_id,
            'pid': self.host.pid, 'port': port,
            'adapter': 'wininet-default-lan',
            'original': original, 'planned': planned, 'actual': None,
            'applied_at': '', 'last_error': '', 'attempts': 0,
        }
        try:
            self._require_live_proxy_target(record)
            self._save_proxy_record_locked(record)
        except system_proxy.SystemProxyError as exc:
            self._proxy_status = 'failed'
            self._proxy_error = str(exc)
            self._proxy_message = '无法接管系统代理：' + str(exc)
            return reject(self._proxy_message)
        try:
            self._require_live_proxy_target(record)
            self.proxy_ctl.write(planned, expected=original)
            self.proxy_ctl.notify()
            actual = self.proxy_ctl.query()
            record['actual'] = actual
            if not system_proxy.matches_planned(planned, actual):
                raise system_proxy.SystemProxyFailed('系统代理设置读回不一致。')
            self._require_live_proxy_target(record)
            record['phase'] = 'active'
            record['applied_at'] = system_proxy.now_iso()
            self._save_proxy_record_locked(record)
        except system_proxy.SystemProxyError as exc:
            record['last_error'] = str(exc)
            message = '接管系统代理失败：' + str(exc)
            restored = self._rollback_proxy_locked(record, original)
            self._proxy_pending = None
            if restored:
                try:
                    self._clear_proxy_record_locked()
                except system_proxy.SystemProxyError as clear_exc:
                    message += '；' + str(clear_exc)
                    self._proxy_record = record
                self._proxy_status = 'failed'
                self._proxy_applied = False
                self._proxy_takeover = 'local'
                self._proxy_repair_required = False
                self._proxy_external = False
                self._proxy_message = message + ' 已恢复原系统代理。'
            else:
                self._proxy_status = 'repair_required'
                self._proxy_applied = False
                self._proxy_takeover = 'local'
                self._proxy_repair_required = True
                self._proxy_needs_restore = True
                self._proxy_external = False
                self._proxy_message = (
                    message + ' 未能确认恢复原系统代理，请使用「修复系统代理」。')
            self._proxy_error = str(exc)
            if not restored and (record.get('actual') is None or
                                 system_proxy.matches_planned(planned, record['actual'])):
                self.error = self._proxy_message
                self.notice = ''
                return False
            return reject(self._proxy_message)
        self._proxy_pending = None
        self._proxy_applied = True
        self._proxy_needs_restore = False
        self._proxy_repair_required = False
        self._proxy_takeover = 'system'
        self._proxy_planned_port = port
        self._proxy_verified_locked()
        self.notice = self._proxy_message
        self._next_proxy_check = time.monotonic() + 2.0
        return True

    def _restore_system_proxy_locked(self, reason='disconnect'):
        record = self._proxy_record
        if record is None:
            try:
                record = self.proxy_ctl.load_record()
            except system_proxy.SystemProxyError as exc:
                self._proxy_error = str(exc)
                self._proxy_status = 'repair_required'
                self._proxy_repair_required = True
                self._proxy_needs_restore = True
                self._proxy_applied = False
                return 'keep_core'
            self._proxy_record = record
        if record is None:
            if self._proxy_applied:
                self._proxy_error = '缺少系统代理恢复记录，无法确认恢复。'
                self._proxy_message = ('系统代理恢复失败：缺少恢复记录，内核保持运行；'
                                       '请检查系统设置。')
                self._proxy_status = 'repair_required'
                self._proxy_repair_required = True
                self._proxy_needs_restore = True
                self._proxy_applied = False
                return 'keep_core'
            return 'ok'
        original = record.get('original')
        planned = record.get('planned')
        if not isinstance(original, dict) or not isinstance(planned, dict):
            self._proxy_error = '系统代理恢复记录不完整，未覆盖当前设置。'
            self._proxy_status = 'repair_required'
            self._proxy_repair_required = True
            self._proxy_needs_restore = True
            return 'keep_core'
        try:
            current = self.proxy_ctl.query()
        except system_proxy.SystemProxyError as exc:
            if reason == 'retry':
                self._proxy_unverified_locked(exc)
                return 'keep_core'
            record['phase'] = 'failed'
            record['last_error'] = str(exc)
            try:
                self._save_proxy_record_locked(record)
            except system_proxy.SystemProxyError:
                pass
            self._proxy_error = '无法确认系统代理当前值：' + str(exc)
            self._proxy_message = ('系统代理恢复失败：无法确认系统代理当前值；'
                                   '内核保持运行，请使用「修复系统代理」。')
            self._proxy_status = 'repair_required'
            self._proxy_repair_required = True
            self._proxy_needs_restore = True
            self._proxy_applied = False
            return 'keep_core'
        if reason == 'retry' and system_proxy.matches_planned(planned, current):
            # The previous read may have failed or the settings may be back.
            # Keep the original recovery record and do not cycle the proxy.
            self._proxy_verified_locked()
            return 'ok'
        if system_proxy.same_exact(current, original):
            cleared = self._finish_proxy_restore_locked(record)
            self._proxy_applied = False
            self._proxy_needs_restore = False
            self._proxy_repair_required = not cleared
            self._proxy_external = False
            self._proxy_takeover = 'local'
            self._proxy_status = 'restored' if cleared else 'repair_required'
            self._proxy_message = ('系统代理已是原值，未覆盖。' if cleared else
                                   '系统代理已为原值，但恢复记录清除失败。')
            self._proxy_error = '' if cleared else '无法清除系统代理恢复记录。'
            return 'ok'
        partial = (system_proxy.owned_partial(record, current)
                   and (record['phase'] in ('applying', 'restoring')
                        or (record.get('partial') and record.get('actual')
                            and system_proxy.same_exact(current, record['actual']))))
        if (record['phase'] == 'external_preserved' or
                not (system_proxy.matches_planned(planned, current) or partial)):
            if (current['fields']['proxy_server'] == planned['fields']['proxy_server']
                    and current['flags']['value'] & system_proxy.PROXY_TYPE_PROXY):
                self._proxy_applied = False
                self._proxy_repair_required = self._proxy_needs_restore = True
                self._proxy_status = 'repair_required'
                self._proxy_error = '外部设置仍指向本机端口，请先在系统设置中更换代理或关闭代理，再重试。'
                self._proxy_message = self._proxy_error
                return 'keep_core'
            # External change after our takeover: preserve it, never overwrite.
            record['phase'] = 'external_preserved'
            record['actual'] = current
            record['last_error'] = ''
            try:
                self._save_proxy_record_locked(record)
            except system_proxy.SystemProxyError:
                pass
            self._proxy_applied = False
            self._proxy_needs_restore = False
            self._proxy_repair_required = False
            self._proxy_external = True
            self._proxy_takeover = 'local'
            self._proxy_status = 'external'
            self._proxy_message = '检测到系统代理已被外部修改，已保留外部值并停止接管。'
            self._proxy_error = ''
            return 'ok'
        record['phase'] = 'restoring'
        try:
            self._save_proxy_record_locked(record)
        except system_proxy.SystemProxyError as exc:
            record['last_error'] = str(exc)
        try:
            self.proxy_ctl.write(original, expected=current)
            self.proxy_ctl.notify()
            back = self.proxy_ctl.query()
            record['actual'] = back
            if not system_proxy.same_exact(back, original):
                raise system_proxy.SystemProxyFailed('恢复后回读与原值不一致。')
            cleared = self._finish_proxy_restore_locked(record)
            self._proxy_applied = False
            self._proxy_needs_restore = False
            self._proxy_repair_required = not cleared
            self._proxy_external = False
            self._proxy_takeover = 'local'
            self._proxy_status = 'restored' if cleared else 'repair_required'
            self._proxy_message = ('已恢复系统代理原值。' if cleared else
                                   '系统代理原值已恢复，但恢复记录清除失败。')
            self._proxy_error = '' if cleared else '无法清除系统代理恢复记录。'
            return 'ok'
        except system_proxy.SystemProxyError as exc:
            record['phase'] = 'failed'
            record['last_error'] = str(exc)
            try:
                record['actual'] = self.proxy_ctl.query()
                record['partial'] = system_proxy.owned_partial(record, record['actual'])
            except system_proxy.SystemProxyError:
                pass
            try:
                self._save_proxy_record_locked(record)
            except system_proxy.SystemProxyError:
                pass
            self._proxy_applied = False
            self._proxy_needs_restore = True
            self._proxy_repair_required = True
            self._proxy_takeover = 'local'
            self._proxy_status = 'repair_required'
            self._proxy_error = str(exc)
            self._proxy_message = (
                '系统代理恢复失败：' + str(exc)
                + ' 内核保持运行；请重试断开或使用「修复系统代理」。')
            return 'keep_core'

    def proxy_confirm(self):
        with self._lock:
            self._check_core()
            if self._proxy_pending is None:
                self.error = '没有待确认的系统代理接管。'
                return self.state()
            pending = self._proxy_pending
            self._proxy_pending = None
            if not self.connected or self.host is None:
                self._proxy_status = 'failed'
                self._proxy_error = '本机代理端口未连接，未修改系统代理。'
                self.error = self._proxy_error
                return self.state()
            self._request_system_proxy_locked(pending)
            return self.state()

    def proxy_cancel(self):
        with self._lock:
            if self._proxy_pending is None:
                self.error = '没有待确认的系统代理接管。'
                return self.state()
            self._proxy_pending = None
            self._proxy_planned_port = 0
            self._proxy_status = 'cancelled'
            self._proxy_takeover = 'local'
            self._proxy_applied = False
            self._proxy_error = ''
            self._proxy_message = ('已取消切换，继续使用 TUN。' if self._tun else
                                   '已取消接管系统代理，继续使用手动代理。')
            self.notice = self._proxy_message
            return self.state()

    def repair_system_proxy(self):
        with self._lock:
            self._check_core()
            if self._proxy_record_error:
                self.error = self._proxy_record_error
                return self.state()
            try:
                record = self._proxy_record or self.proxy_ctl.load_record()
            except system_proxy.SystemProxyError as exc:
                self._proxy_error = str(exc)
                self._proxy_status = 'repair_required'
                self._proxy_repair_required = True
                self.error = str(exc)
                return self.state()
            if record is None:
                if self._proxy_applied:
                    self._proxy_error = '缺少系统代理恢复记录，无法确认恢复。'
                    self._proxy_status = 'repair_required'
                    self._proxy_repair_required = True
                    self._proxy_needs_restore = True
                    self.error = self._proxy_error
                else:
                    self.error = ''
                    self.notice = '没有待修复的系统代理恢复记录。'
                return self.state()
            self._proxy_record = record
            self._proxy_existing = system_proxy.describe(record['original'])
            self._proxy_original_summary = self._proxy_existing
            outcome = self._restore_system_proxy_locked('repair')
            self.error = self._proxy_error if outcome != 'ok' or self._proxy_repair_required else ''
            self.notice = '' if self.error else self._proxy_message
            if (not self.connected and not self.error and self._recovery_required
                    and isinstance(self._journal_record, dict)
                    and self._journal_record.get('phase') in ('restore_pending', 'fail_closed')):
                if self._journal_clear():
                    self._recovery_required = False
            if not self.connected and not self.error:
                self.status = 'imported' if self.model is not None else 'idle'
            return self.state()

    def _proxy_unverified_locked(self, exc):
        self._proxy_error = '无法确认系统代理当前状态：' + str(exc)
        self._proxy_status = 'unverified'
        self._proxy_message = self._proxy_error

    def _proxy_verified_locked(self):
        self._proxy_status = 'applied'
        self._proxy_external = False
        self._proxy_error = ''
        self._proxy_message = (
            '系统代理已接管为 127.0.0.1:{}（原状态：{}），断开时恢复。').format(
                self._proxy_planned_port, self._proxy_existing)

    def _check_proxy_read_locked(self):
        if not self._proxy_applied:
            return
        self._next_proxy_check = time.monotonic() + 2.0
        record = self._proxy_record
        if not isinstance(record, dict):
            return
        planned = record.get('planned')
        original = record.get('original')
        try:
            current = self.proxy_ctl.query()
        except system_proxy.SystemProxyError as exc:
            self._proxy_unverified_locked(exc)
            return
        self._proxy_error = ''
        if isinstance(original, dict) and system_proxy.same_exact(current, original):
            self._proxy_external = True
            self._proxy_status = 'external_detected'
            self._proxy_message = '系统代理已被外部恢复为原值；断开时不再写回。'
        elif not system_proxy.matches_planned(planned, current):
            self._proxy_external = True
            self._proxy_status = 'external_detected'
            self._proxy_message = '检测到系统代理已被外部修改；断开时将保留外部值。'
        elif self._proxy_status in ('external_detected', 'unverified'):
            self._proxy_verified_locked()

    def _sync_active_snapshot(self):
        entry = self._active_entry()
        if entry is None:
            return
        if self._revision(entry) == self._loaded_snapshot_sha:
            return
        try:
            raw = self.vault.read_blob(entry['snapshot_file'],
                                       subscription_vault.SNAPSHOT_DIR)
            if subscription_vault.sha256_hex(raw) != entry['snapshot_sha256']:
                raise subscription_vault.VaultError('订阅快照校验失败。')
            model = subscription_vault.normalize_snapshot(raw, entry, self.vault)
        except Exception as exc:
            raise Problem('刷新后的订阅快照无法加载：' + self._describe_error(exc)) from None
        self.model = model
        self._loaded_snapshot_sha = self._revision(entry)
        self.snapshot = subscriptions.RawSnapshot(
            entry['source'] if entry['kind'] == 'local' else entry['display'],
            raw, entry['snapshot_sha256'])
        self._memory = self.store.load()

    def _new_host(self, port):
        self.cores_root.mkdir(parents=True, exist_ok=True)
        factory = self.host_factory or core_host.CoreHost
        host = factory(str(self.core_path), self.expected_sha256, self.expected_version,
                       work_root=str(self.cores_root), port=port,
                       startup_timeout=10.0, stop_timeout=5.0)
        if isinstance(host, core_host.CoreHost):
            host.timeline = self._diag.log
        return host

    def _start_tun_locked(self, bridge):
        self._tun = bridge
        started = time.monotonic()
        self._diag.log.emit('tun.start', interface=bridge.index if isinstance(bridge.index, int) else None,
                            ipv6=bridge.dual is True, pid=self.host.pid)
        try:
            bridge.start(self.host)
        except Exception as exc:
            self._diag.log.emit('tun.failure', error=self._describe_error(exc), ms=diagnostics.elapsed(started))
            raise
        self._diag.log.emit('tun.ready', ms=diagnostics.elapsed(started), pid=self.host.pid, native=True)

    def _stop_tun_locked(self):
        bridge, self._tun = self._tun, None
        if bridge is not None:
            started = time.monotonic()
            try:
                interruption = bridge.stop()
                if isinstance(interruption, str) and interruption:
                    self._diag.log.emit('tun.interrupted', error=interruption, ms=diagnostics.elapsed(started))
            except Exception as exc:
                failure = str(exc) if isinstance(exc, tun_bridge.TunError) else 'TUN 清理未确认，请检查网卡和路由。'
                self._diag.log.emit('tun.stop_failed', error=failure, ms=diagnostics.elapsed(started))
                return failure
            self._diag.log.emit('tun.stop', ms=diagnostics.elapsed(started))
        return ''

    def _prepare_tun(self, original=None):
        if self.residential_config.get('apps') or self._firefox_record():
            raise Problem('TUN 应用分流尚未完成验证。请先关闭应用策略和 Firefox 独立绑定。')
        snapshot = system_proxy.normalize_snapshot(original if original is not None
                                                   else self.proxy_ctl.query())
        flags = snapshot['flags']['value'] or 0
        if (snapshot.get('restricted') or not snapshot.get('available', True)
                or snapshot['fields']['proxy_enable']['value']
                or flags & (system_proxy.PROXY_TYPE_PROXY | system_proxy.PROXY_TYPE_AUTO_PROXY_URL)):
            raise Problem('系统代理正在使用或无法核验。请关闭其他代理接管后再启用 TUN。')
        return tun_bridge.Bridge()

    def _bind_uplink_locked(self, interface):
        # CoreAPI injects the physical interface on every reload while TUN is active.
        self.host.tun_uplink = interface
        self._apply_live_policy(self.mode, self._front_in_use, persist_normal_mode=False,
                                notice_text='已更新内核网络出口。')
        return self.connected and not self.error

    def _leave_tun_locked(self):
        failure = self._stop_tun_locked()
        if failure or not self._bind_uplink_locked(None):
            self._fail_closed('' if failure else '无法恢复默认网络出口，已停止代理。', tun_failure=failure)
            return False
        self.notice = '已切换为手动代理。'
        return True

    def _promote_tun_locked(self, original):
        # Windows cannot elevate an already-running PID. Request UAC before
        # releasing the user's current connection. Never run two forwarding cores.
        previous = self.host
        port = previous.port
        try:
            launcher = tun_bridge.Supervisor()
        except Exception as exc:
            return self._error_result(self._describe_error(exc))
        try:
            if not previous.running:
                self._check_core()
                return self.state()
            disconnected = self.disconnect()
            if disconnected['error'] or disconnected['connected'] or previous.running:
                return disconnected
            if original is not None and (self._proxy_external or
                    not system_proxy.same_exact(original, self.proxy_ctl.query())):
                return self._error_result('系统代理被外部修改，已停止切换。')
            result = self.connect(port, 'tun', _launcher=launcher)
            if result.get('tunActive'):
                return result
            message = result.get('error') or '无法启用 TUN。'
        except Exception as exc:
            message = self._describe_error(exc)
        finally:
            if getattr(self.host, 'tun_launcher', None) is not launcher:
                launcher.close()
        if self.connected or self._recovery_required or self._proxy_repair_required:
            return self._error_result(message)
        restored = self.connect(port, 'local')
        if not restored.get('connected'):
            return self._error_result(message + ' 原连接未能恢复。')
        if original is not None:
            pending = dict(port=self.host.port, pid=self.host.pid,
                           instance_id=self.host.instance_id, original=original)
            self._request_system_proxy_locked(pending, switching=True)
        restored_mode = '系统代理' if self._proxy_applied else '手动代理'
        return self._error_result(message + ' 当前使用' + restored_mode + '。')

    def switch_takeover(self, takeover, *, apply_if_idle=False):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if not self.connected or not self.host:
                return self._error_result('连接已断开，请重新连接。')
            if takeover not in ('local', 'system', 'tun'):
                return self._error_result('接管方式无效。')
            if self._proxy_repair_required or self._proxy_record_error or self._proxy_needs_restore:
                return self._error_result('请先修复系统代理。')
            if self._proxy_pending:
                return self._error_result('请先确认或取消系统代理接管。')
            self.error = self.notice = ''
            current = 'tun' if self._tun else 'system' if self._proxy_applied else 'local'
            if takeover == current == 'system' and self._proxy_status in ('external_detected', 'unverified'):
                # _proxy_applied retains recovery ownership even when WinINET
                # no longer points to us. Only an explicit click may reacquire it.
                result = self._restore_system_proxy_locked('retry')
                if result != 'ok' or self._proxy_repair_required:
                    return self._error_result(self._proxy_message or '无法重新接管系统代理。')
                if self._proxy_applied:
                    return self.state()
            elif takeover == current:
                return self.state()
            if takeover == 'system':
                # Leave TUN running while any conflicting settings await confirmation.
                self._request_system_proxy_locked(switching=True, apply_if_idle=apply_if_idle)
                return self.state()
            if current == 'tun':
                self._leave_tun_locked()
                return self.state()

            original = None
            if current == 'system':
                if not self._proxy_record:
                    return self._error_result('系统代理恢复记录缺失，请先修复。')
                original = self._proxy_record['original']
            if takeover == 'tun':
                if not tun_bridge.available():
                    return self._error_result('此版本缺少 TUN 组件。')
                try:
                    bridge = self._prepare_tun(original)
                    if isinstance(self.host, core_host.CoreHost) and not getattr(self.host, 'tun_launcher', None):
                        return self._promote_tun_locked(original)
                except Exception as exc:
                    return self._error_result(self._describe_error(exc))
            if original is not None:
                result = self._restore_system_proxy_locked('switch')
                if result != 'ok' or self._proxy_repair_required or self._proxy_external:
                    return self._error_result(self._proxy_message or '未确认系统代理已恢复，已停止切换。')
            if takeover == 'local':
                self.notice = '已切换为手动代理。'
                return self.state()
            try:
                if original is not None and not system_proxy.same_exact(original, self.proxy_ctl.query()):
                    raise Problem('系统代理已被外部修改，未启用 TUN。')
                if not self._bind_uplink_locked(bridge.interface):
                    raise Problem(self.error or '绑定网络出口失败。')
                self._start_tun_locked(bridge)
                self.notice = '已切换到 TUN。'
            except Exception as exc:
                message = self._describe_error(exc)
                if self.connected and not self._leave_tun_locked():
                    return self.state()
                if self.connected and original is not None:
                    # Restore only our previously approved setting, never overwrite a new one.
                    pending = dict(port=self.host.port, pid=self.host.pid,
                                   instance_id=self.host.instance_id, original=original)
                    self._request_system_proxy_locked(pending, switching=True)
                self.error = message + (' 已恢复系统代理。' if self._proxy_applied else
                    ' 仍可使用手动代理。' if self.connected else ' 已断开。')
                self.notice = ''
            return self.state()

    def connect(self, port=None, takeover='local', *, apply_if_idle=False, _launcher=None):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if takeover == 'tun' and (self.connected or not tun_bridge.available()):
                self.error = ('请先断开当前连接再启用 TUN。' if self.connected
                              else '此版本缺少 TUN 组件，请使用完整的 Windows 1.2.4 安装包。')
                return self.state()
            if takeover not in ('local', 'system', 'tun'):
                self.error = '接管方式无效。'
                return self.state()
            if (self._proxy_repair_required or self._proxy_record_error
                    or self._proxy_needs_restore):
                self.error = '存在待修复的系统代理恢复记录，请先使用「修复系统代理」。'
                if not self.connected:
                    self.status = 'error'
                return self.state()
            if self.connected:
                self.error = '已连接本机代理端口，请先断开。'
                return self.state()
            if (self._proxy_record is not None
                    and self._proxy_record.get('phase') == 'external_preserved'):
                try:
                    self._clear_proxy_record_locked()
                except system_proxy.SystemProxyError:
                    pass
                if self._proxy_record is None:
                    self._proxy_status = 'idle'
                    self._proxy_external = False
                    self._proxy_message = ''
                    self._proxy_error = ''
            if self._residential_error:
                self.error = self._residential_error
                self.status = 'error'
                return self.state()
            ff_record = self._firefox_record()
            if ff_record is not None:
                if not self._firefox_matches_record(ff_record):
                    self.error = 'Firefox 个人配置已被占用、外部修改或丢失，未覆盖外部修改，已阻止连接。'
                    self.status = 'error'
                    return self.state()
                if not self._ensure_firefox_gate_locked():
                    self.error = self._firefox_gate_error or 'Firefox 专用入口不可用，已阻止连接。'
                    self.status = 'error'
                    return self.state()
            if self.model is None:
                self.error = '请先导入本地 Clash Meta YAML 配置或选择订阅。'
                self.status = 'error'
                return self.state()
            try:
                self._sync_active_snapshot()
            except Problem as exc:
                self.error = str(exc)
                self.status = 'error'
                return self.state()
            try:
                requested_port = self._parse_port(port)
            except Problem as exc:
                self.error = str(exc)
                self.status = 'error'
                return self.state()
            if self.core_path is None or not Path(self.core_path).is_absolute():
                self.error = '内核路径必须是明确的本机绝对路径。'
                self.status = 'error'
                return self.state()
            front = self._effective_front(self.model, self.source_key)
            res_cfg = copy.deepcopy(self.residential_config)
            try:
                # Validate profile, application paths, front and chain targets
                # before starting a new kernel process.
                residential_policy.PolicyBuilder(
                    self.model, port=1, normal_mode=self.mode,
                    normal_front=front if self.mode == 'global' else '',
                    residential_enabled=bool(res_cfg.get('enabled')),
                    residential_mode=res_cfg.get('mode', 'rule'),
                    follow_selection=self._follow_selection(self.source_key),
                    residential_front=self._residential_front(self.model, self.source_key),
                    profile=res_cfg.get('profile'), apps=res_cfg.get('apps', []),
                    path_validator=self._path_validator).compile(self.model)
            except Exception as exc:
                if (isinstance(exc, config_model.ConfigError) and exc.code == 'xray_front'
                        and self._active_entry() and self.model.proxy_names()):
                    self.error = '请先选择住宅前置节点，再连接。'
                    return self._choose_front(self._active_entry(), self.model)
                self.error = self._describe_error(exc)
                self.status = 'error'
                return self.state()
            self._cancel_delays_locked()
            if self._delay_host is not None:
                return self.state()
            self.error = ''
            self.notice = ''
            self._clear_delay_results_locked()
            self._traffic = self._empty_traffic()
            self._next_traffic = 0.0
            host = None
            session = None
            if not self._journal_write('starting', 'connect'):
                self.error = '无法记录事务恢复状态，未连接。'
                self.status = 'error'
                return self.state()
            try:
                setup_started = time.monotonic()
                bridge = self._prepare_tun() if takeover == 'tun' else None
                host = self._new_host(requested_port)
                if bridge is not None:
                    host.tun_uplink = bridge.interface
                    if isinstance(host, core_host.CoreHost):
                        host.tun_launcher = _launcher or tun_bridge.Supervisor()
                core_started = time.monotonic()
                host.start()
                policy_started = time.monotonic()
                if not self._journal_write('applying', 'connect', host=host):
                    raise Problem('无法记录事务恢复状态，未连接。')
                if self.api_factory is not None:
                    api = self.api_factory(host)
                else:
                    api = core_api.CoreAPI(host, timeout=4.0)
                session = subscriptions.ConfigSession(host, api)
                builder_factory = self._policy_builder_factory(
                    host, self.model, self.source_key, normal_mode=self.mode,
                    normal_front=front if self.mode == 'global' else None,
                    res_config=res_cfg)
                result = self._apply_with_memory(
                    session, builder_factory=builder_factory,
                    base_model=self.model, key=self.source_key)
                groups = result.groups
                self.host = host
                self.api = api
                self.config_session = session
                self.active_result = result
                self.live_groups = groups
                self._update_digest(result.rules)
                self._next_readback = 0.0
                self.connected = True
                self.status = 'connected'
                self._front_in_use = front if self.mode == 'global' else ''
                self._residential_active = bool(res_cfg.get('enabled'))
                self._delay_epoch += 1
                if self._residential_active:
                    self.notice = '已连接本机代理端口 127.0.0.1:{}（住宅已开启：{}，普通模式暂停）。'.format(
                        host.port, '住宅全局' if res_cfg.get('mode') == 'global' else '住宅规则')
                else:
                    self.notice = '已连接本机代理端口 127.0.0.1:{}（普通模式：{}）。'.format(
                        host.port, subscription_policy.MODE_LABELS.get(self.mode, self.mode))
                if self.mode == 'global' and front:
                    self._memory.setdefault('fronts', {})[self.source_key] = front
                self._remember_confirmed(self.live_groups)
                try:
                    self._finish_refresh(True)
                except Problem as exc:
                    self.error = str(exc)
                if not self._journal_write('connected', 'connect', host=host):
                    self._fail_closed('无法保存事务恢复记录，已安全断开。')
                    return self.state()
                self._proxy_pending = None
                self._watch.seal_opening()
                takeover_started = time.monotonic()
                self._diag.log.emit('connect.prepared', setup_ms=round(1000*(core_started-setup_started)),
                                    core_ms=round(1000*(policy_started-core_started)),
                                    policy_ms=round(1000*(takeover_started-policy_started)))
                if bridge is not None:
                    self._start_tun_locked(bridge)
                    self.notice = 'TUN 已连接，系统代理设置保持不变。'
                elif takeover == 'system':
                    if not self._request_system_proxy_locked(apply_if_idle=apply_if_idle):
                        return self.state()
                else:
                    self._proxy_takeover = 'local'
                    if self._proxy_record is None:
                        self._proxy_status = 'idle'
                        self._proxy_message = ''
                        self._proxy_error = ''
                self._diag.log.emit('connect.takeover', takeover=takeover, ms=diagnostics.elapsed(takeover_started))
                return self.state()
            except Exception as exc:
                cleanup = self._stop_tun_locked()
                if host is not None:
                    try:
                        host.stop()
                        if getattr(host, 'tun_launcher', None) is not None:
                            host.tun_launcher.close()
                    except Exception:
                        pass
                self.host = None
                self.api = None
                self.config_session = None
                self.active_result = None
                self.live_groups = None
                self.connected = False
                self._residential_active = False
                self._replace_builder(None)
                self._revoke_firefox_locked()
                self._firefox_ctx = None
                self._firefox_cleanup_error = ''
                if cleanup:
                    self._journal_write('restore_pending', 'connect', error=cleanup)
                elif not (self._proxy_applied or self._proxy_needs_restore
                          or self._proxy_repair_required or self._proxy_record_error):
                    self._journal_clear()
                self.status = 'error'
                self.notice = ''
                self.error = self._describe_error(exc)
                if cleanup and cleanup != self.error:
                    self.error += cleanup
                if session is not None:
                    try:
                        self._finish_refresh(False)
                    except Problem:
                        self.error += ' 上次订阅快照恢复待确认。'
                return self.state()

    def disconnect(self):
        with self._lock:
            self._check_core()
            had_live_session = bool(self.connected or self.host is not None
                                    or self._proxy_applied or self._proxy_needs_restore)
            self._revoke_firefox_locked()
            cancelled_pending = False
            if self._proxy_pending is not None:
                self._proxy_pending = None
                cancelled_pending = True
                if self._proxy_status == 'confirm':
                    self._proxy_status = 'cancelled'
                    self._proxy_message = '已取消系统代理接管并断开本机端口。'
            restore_message = ''
            had_tun = self._tun is not None
            tun_failure = self._stop_tun_locked()
            if self._proxy_applied or self._proxy_needs_restore:
                outcome = self._restore_system_proxy_locked('disconnect')
                if outcome == 'keep_core':
                    self._firefox_ctx = None
                    if self.connected:
                        self.status = 'connected'
                    self.error = (self._proxy_message or self._proxy_error
                                  or '系统代理恢复失败，内核保持运行。')
                    self.notice = ''
                    self._journal_write('restore_pending', 'disconnect', host=self.host,
                                        error=self.error)
                    return self.state()
                restore_message = self._proxy_message
            self._cancel_delays_locked()
            host = self.host
            self.host = None
            self.api = None
            self.config_session = None
            self.active_result = None
            self.live_groups = None
            self.connected = False
            self._delay_epoch += 1
            self._clear_delay_results_locked()
            self._rule_digest = ''
            self._front_in_use = ''
            self._residential_active = False
            self._replace_builder(None)
            self._firefox_ctx = None
            self._firefox_cleanup_error = ''
            self._firefox_cleanup_result = None
            self._traffic = self._empty_traffic()
            self._next_traffic = 0.0
            failure = tun_failure
            if host is not None:
                try:
                    host.stop()
                except Exception as exc:
                    failure += '断开时内核清理失败：' + self._describe_error(exc)
            if failure:
                self.status = 'error'
                self.error = failure
                self.notice = ''
                self._journal_write('restore_pending', 'disconnect', error=failure)
            else:
                self.status = 'imported' if self.model is not None else 'idle'
                self.error = ''
                if had_tun:
                    self.notice = '已断开 TUN 和本机代理端口。'
                elif self._proxy_status == 'restored':
                    self.notice = '已恢复系统代理并断开本机代理端口。'
                    self._proxy_message = '已恢复系统代理原值。'
                elif self._proxy_status == 'external':
                    self.notice = self._proxy_message
                elif cancelled_pending:
                    self.notice = '已取消系统代理接管并断开本机代理端口。'
                else:
                    self.notice = '已断开本机代理端口。' if host is not None else '当前未连接。'
                if restore_message and self._proxy_status == 'restored':
                    self.notice = '已恢复系统代理并断开本机代理端口。'
                if (had_live_session and not self._proxy_repair_required
                        and not self._proxy_needs_restore and not self._proxy_record_error):
                    self._journal_clear()
                elif self._recovery_required:
                    self.status = 'error'
                    self.error = ('检测到上次事务未正常完成或恢复记录损坏，请先执行恢复检查'
                                  '（恢复联网或保留保护配置）。')
            return self.state()

    def select(self, group, node):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self.model is None:
                self.error = '请先选择订阅。'
                return self.state()
            group = _safe_text(group, config_model.MAX_NAME_LENGTH)
            node = _safe_text(node, config_model.MAX_NAME_LENGTH)
            definitions = self.model.groups()
            definition = definitions.get(group)
            if definition is None:
                self.error = '策略组不存在。'
                return self.state()
            if str(definition.get('type', '')).lower() != 'select':
                self.error = '自动策略组只读，不能手动切换。'
                return self.state()
            if node not in self.model.expected_group_members(definition):
                return self._error_result('节点不在该策略组中。')
            target = self._picked_target(self.model, self.source_key, {group: node})
            residential = bool(self.residential_config.get('enabled'))
            if (residential or self.mode == 'global') and not target:
                return self._error_result('当前模式需要代理节点，请选择有效节点。')
            if (residential and (self.residential_config.get('profile') or {}).get('engine') == 'xray'
                    and target not in self.model.proxy_names()):
                return self._error_result('Xray 住宅需要选择具体前置节点。')
            if not self.connected:
                previous = copy.deepcopy(self._memory)
                entry = self._memory['sources'].setdefault(self.source_key, {'groups': {}})
                entry['groups'][group] = node
                entry['picked'] = group
                self._memory['fronts'].pop(self.source_key, None)
                if not self._save_memory():
                    self._memory = previous
                    return self._error_result('未能保存节点选择，请重试。')
                self.status = 'imported'
                self.error = ''
                self.notice = '已选择 {}，连接时生效。'.format(node)
                return self.state()
            try:
                groups = self.api.groups()
                current = groups.get(group)
                if not isinstance(current, dict) or node not in (current.get('all') or []):
                    raise Problem('节点不在该策略组中。')
                if residential or self.mode == 'global':
                    return self._apply_live_policy(
                        self.mode, target, front_override=target, persist_normal_mode=False,
                        required_selection={group: node},
                        notice_text='已切换到 {}（{}）。'.format(node, group))
                if current.get('now') != node:
                    if not self._journal_write('applying', 'select', host=self.host):
                        raise Problem('无法记录事务状态，未切换节点。')
                    self.api.select(group, node)
                groups = self.api.groups()
                if groups.get(group, {}).get('now') != node:
                    raise Problem('内核未确认节点选择。')
                self._cancel_delays_locked()
                self._delay_epoch += 1
                self.live_groups = groups
                self.status = 'connected'
                self.error = ''
                self.notice = '已切换到 {}（{}）。'.format(node, group)
                self._remember_confirmed(groups, group)
                self._journal_write('connected', 'select', host=self.host)
            except Exception as exc:
                self._check_core()
                if not self.connected:
                    return self.state()
                try:
                    self.live_groups = self.api.groups()
                except Exception:
                    self._check_core(controller_lost=True)
                    if not self.connected:
                        return self.state()
                    self.disconnect()
                    self.status = 'error'
                    self.error = self.error or '切换后无法确认节点，已断开本机端口。'
                    self.notice = ''
                    return self.state()
                self.status = 'connected'
                self.error = self._describe_error(exc)
            return self.state()

    # --------------------------------------------------- subscriptions / modes
    def add_https(self, url=None, name=None):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            try:
                registry = self._require_registry()
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            if not isinstance(url, str):
                self.error = '请输入 HTTPS 订阅地址。'
                return self.state()
            url = url.strip()
            if len(url) > subscription_fetch.MAX_URL_LENGTH:
                self.error = '订阅地址超过长度限制。'
                return self.state()
            try:
                subscription_fetch.validate_https_url(url)
            except subscription_fetch.FetchError as exc:
                self.error = str(exc)
                return self.state()
            identity = subscription_vault.source_identity('https', url)
            for item in registry.get('subscriptions', []):
                if item.get('kind') == 'https' and item.get('source_hash') == identity:
                    result = self.refresh_subscription(item['id'])
                    if not result['error']:
                        result['importedId'] = item['id']
                    return result
            if len(registry.get('subscriptions', [])) >= subscription_vault.MAX_SUBSCRIPTIONS:
                self.error = '订阅数量超过限制。'
                return self.state()
            try:
                fetched = self.fetcher.fetch(url)
            except subscription_fetch.FetchError as exc:
                self.error = 'HTTPS 订阅获取失败：' + str(exc)
                return self.state()
            except Exception:
                self.error = 'HTTPS 订阅获取失败。'
                return self.state()
            try:
                model, updates = self._prepare_new_remote(fetched.data)
            except Exception as exc:
                self.error = 'HTTPS 订阅导入失败：' + self._describe_error(exc)
                return self.state()
            ident = self._next_ident(registry)
            display = subscription_fetch.safe_display_url(url)
            manual_name = subscription_vault.clean_name(name, '')
            chosen_name = manual_name or fetched.title or 'HTTPS 订阅'
            stamp = subscription_vault.now_iso()
            rel = None
            try:
                rel, digest, size = self._write_snapshot_blob(ident, fetched.data)
                providers, provider_blobs = self._write_provider_blobs(ident, updates)
            except Problem as exc:
                if rel is not None:
                    self.vault.delete_blob(rel)
                self.error = str(exc)
                return self.state()
            new_blobs = [rel] + list(provider_blobs)
            new_entry = {
                'id': ident, 'name': chosen_name, 'kind': 'https', 'source': url,
                'auto_name': not manual_name,
                'display': display, 'source_hash': identity,
                'snapshot_file': rel, 'snapshot_sha256': digest, 'snapshot_size': size,
                'updated_at': stamp, 'last_attempt_at': stamp,
                'refresh_status': 'ok', 'refresh_error': '',
                'usage': self._usage_copy({'usage': fetched.usage}),
                'etag': fetched.etag, 'last_modified': fetched.last_modified,
                'providers': providers,
            }
            activate = (not self.connected and self.active_id is None
                        and self.model is None)
            new_registry = copy.deepcopy(registry)
            new_registry['subscriptions'].append(new_entry)
            if activate:
                new_registry['active_id'] = ident
            try:
                self._save_registry_or_cleanup(new_registry, new_blobs)
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            self.error = ''
            if activate:
                self.active_id = ident
                self.model = model
                self._loaded_snapshot_sha = self._revision(new_entry)
                self.snapshot = subscriptions.RawSnapshot(display, fetched.data, digest)
                self.source_key = ident
                self._memory = self.store.load()
                self.live_groups = None
                self.config_session = None
                self.active_result = None
                self._rule_digest = ''
                self._cancel_delays_locked()
                self._clear_delay_results_locked()
                self._traffic = self._empty_traffic()
                self._next_traffic = 0.0
                self.status = 'imported'
                self.notice = '已添加并激活订阅：{}。'.format(chosen_name)
            else:
                self.notice = ('已添加订阅：{}（当前连接未改变）。'.format(chosen_name)
                               if self.connected else
                               '已添加订阅：{}（未切换当前订阅）。'.format(chosen_name))
            result = self.state()
            result['importedId'] = ident
            return result

    def refresh_subscription(self, ident=None):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            try:
                registry = self._require_registry()
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            if not isinstance(ident, str) or not ident:
                ident = self.active_id
            entry = self._entry(ident) if ident else None
            if entry is None:
                self.error = '未找到要刷新的订阅。'
                return self.state()
            stamp = subscription_vault.now_iso()
            try:
                if entry['kind'] == 'local':
                    raw = subscriptions.read_snapshot(entry['source']).data
                    usage = subscription_fetch.unknown_usage()
                    etag, last_modified = '', ''
                else:
                    try:
                        fetched = self.fetcher.fetch(entry['source'])
                    except subscription_fetch.FetchError as exc:
                        raise Problem('订阅获取失败：' + str(exc)) from None
                    raw = fetched.data
                    usage = fetched.usage
                    etag, last_modified = fetched.etag, fetched.last_modified
                model, updates = self._prepare_new_remote(raw)
            except Exception as exc:
                failure = self._describe_error(exc)
                if not failure.startswith(('订阅刷新失败', '本地订阅刷新失败', '订阅获取失败')):
                    failure = '订阅刷新失败：' + failure
                failure = failure.rstrip('。') + '。本次更新失败，仍显示上次成功的数据。'
                new_registry = copy.deepcopy(registry)
                target = self._entry_from(new_registry, ident)
                if target is not None:
                    target['last_attempt_at'] = stamp
                    target['refresh_status'] = 'error'
                    target['refresh_error'] = _safe_text(failure, 300)
                    try:
                        self._save_registry_or_cleanup(new_registry, [])
                    except Problem as save_exc:
                        failure += '；' + str(save_exc)
                self.error = failure
                return self.state()
            rel = None
            try:
                rel, digest, size = self._write_snapshot_blob(ident, raw)
                providers, provider_blobs = self._write_provider_blobs(ident, updates)
            except Problem as exc:
                if rel is not None:
                    self.vault.delete_blob(rel)
                self.error = str(exc)
                return self.state()
            new_blobs = [rel] + list(provider_blobs)
            new_registry = copy.deepcopy(registry)
            target = self._entry_from(new_registry, ident)
            # Keep the confirmed snapshot even across repeated pending refreshes
            # and process restarts. The registry swap is the sole commit point.
            target['previous'] = copy.deepcopy(entry.get('previous', entry))
            if entry['kind'] == 'https' and entry.get('auto_name') and fetched.title:
                target['name'] = fetched.title
            target.update({
                'snapshot_file': rel, 'snapshot_sha256': digest, 'snapshot_size': size,
                'updated_at': stamp, 'last_attempt_at': stamp,
                'refresh_status': 'ok', 'refresh_error': '',
                'usage': self._usage_copy({'usage': usage}),
                'etag': etag, 'last_modified': last_modified,
                'providers': providers,
            })
            try:
                self._save_registry_or_cleanup(new_registry, new_blobs)
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            self._cleanup_replaced(entry, target)
            self.error = ''
            active = ident == self.active_id
            if active and not self.connected:
                self.model = model
                self._loaded_snapshot_sha = self._revision(target)
                self.snapshot = subscriptions.RawSnapshot(
                    entry['source'] if entry['kind'] == 'local' else entry['display'],
                    raw, digest)
                self.source_key = ident
                self._memory = self.store.load()
                self.live_groups = None
                self.config_session = None
                self.active_result = None
                self._rule_digest = ''
                self._cancel_delays_locked()
                self._clear_delay_results_locked()
                self._traffic = self._empty_traffic()
                self._next_traffic = 0.0
                self.status = 'imported'
                self.notice = '已刷新当前订阅：{}。'.format(target['name'])
            elif active and self.connected:
                self.notice = '当前订阅已刷新；现有连接继续使用上次确认的配置，重新连接后生效。'
            else:
                self.notice = '已刷新备用订阅：{}，当前连接未改变。'.format(target['name'])
            return self.state()

    @staticmethod
    def _entry_from(registry, ident):
        for item in registry.get('subscriptions', []):
            if isinstance(item, dict) and item.get('id') == ident:
                return item
        return None

    def rename_subscription(self, ident, name):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            try:
                registry = self._require_registry()
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            entry = self._entry(ident) if isinstance(ident, str) else None
            if entry is None:
                self.error = '未找到要重命名的订阅。'
                return self.state()
            if not isinstance(name, str) or not name.strip():
                self.error = '订阅名称不能为空。'
                return self.state()
            cleaned = subscription_vault.clean_name(name, '')
            if not cleaned:
                self.error = '订阅名称不能为空。'
                return self.state()
            new_registry = copy.deepcopy(registry)
            target = self._entry_from(new_registry, ident)
            target['name'] = cleaned
            target['auto_name'] = False
            try:
                self._save_registry_or_cleanup(new_registry, [])
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            self.error = ''
            self.notice = '已重命名订阅：{}。'.format(cleaned)
            return self.state()

    def _switch_token(self, entry):
        # Bind a pending live switch to this session and the exact target snapshot,
        # without invalidating it on unrelated automatic group changes.
        identity = (self.active_id, id(self.host), id(self._active_builder),
                    entry['id'], self._revision(entry))
        return hashlib.sha256(repr(identity).encode('utf8')).hexdigest()

    def _choose_front(self, entry, model):
        reply = self.state()
        reply['frontChoice'] = {
            'id': entry['id'], 'name': entry['name'], 'nodes': model.proxy_names(),
            'live': self.connected,
            'revision': self._switch_token(entry) if self.connected else reply['atlas']['revision'],
        }
        return reply

    def switch_subscription(self, ident, *, chosen=None, revision=None,
                            automatic=False, target_group=''):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            try:
                registry = self._require_registry()
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            if not isinstance(ident, str) or not ident:
                self.error = '未选择要切换的订阅。'
                return self.state()
            entry = self._entry(ident)
            if entry is None:
                self.error = '未找到要切换的订阅。'
                return self.state()
            if chosen is not None and (not self.connected or revision != self._switch_token(entry)):
                return self._error_result('连接或订阅已变化，请重新选择订阅。')
            if ident == self.active_id and (self.connected or self.model is not None):
                self.error = ''
                self.notice = '当前已是该订阅。'
                return self.state()
            try:
                raw = self.vault.read_blob(entry['snapshot_file'],
                                           subscription_vault.SNAPSHOT_DIR)
                if subscription_vault.sha256_hex(raw) != entry['snapshot_sha256']:
                    raise subscription_vault.VaultError('订阅快照校验失败。')
                new_model = subscription_vault.normalize_snapshot(raw, entry, self.vault)
            except Exception as exc:
                self.error = '切换订阅失败，当前订阅保持不变：' + self._describe_error(exc)
                return self.state()
            front = (self._picked_target(new_model, ident) if self._picked_group(ident)
                     else subscription_policy.derive_front(new_model, self._remembered_front(ident), None))
            res_cfg = copy.deepcopy(self.residential_config)
            if chosen is not None:
                manual_choice = res_cfg.get('enabled') and (res_cfg.get('profile') or {}).get('engine') == 'xray'
                if ((not automatic and not manual_choice)
                        or not isinstance(chosen, str) or chosen not in new_model.proxy_names()):
                    return self._error_result('前置节点无效，请重新选择。')
                front = chosen
            needs_front = False
            try:
                residential_policy.PolicyBuilder(
                    new_model, port=1, normal_mode=self.mode,
                    normal_front=front if self.mode == 'global' else '',
                    residential_enabled=bool(res_cfg.get('enabled')),
                    residential_mode=res_cfg.get('mode', 'rule'),
                    follow_selection=chosen is not None or self._follow_selection(ident),
                    residential_front=self._residential_front(new_model, ident, chosen),
                    profile=res_cfg.get('profile'), apps=res_cfg.get('apps', []),
                    path_validator=self._path_validator).compile(new_model)
            except Exception as exc:
                if not (isinstance(exc, config_model.ConfigError) and exc.code == 'xray_front'
                        and chosen is None and new_model.proxy_names()):
                    self.error = '切换订阅失败：' + self._describe_error(exc)
                    return self.state()
                # No live policy is changed until a concrete node has been chosen.
                # Offline switching can commit now. Connect still validates the entire policy.
                if self.connected:
                    self.error = ''
                    self.notice = ''
                    return self._choose_front(entry, new_model)
                needs_front = True
            snapshot_source = entry['source'] if entry['kind'] == 'local' else entry['display']
            if not self.connected:
                new_registry = copy.deepcopy(registry)
                new_registry['active_id'] = ident
                try:
                    self._save_registry_or_cleanup(new_registry, [])
                except Problem as exc:
                    self.error = str(exc)
                    return self.state()
                self.active_id = ident
                self.model = new_model
                self._loaded_snapshot_sha = self._revision(entry)
                self.snapshot = subscriptions.RawSnapshot(
                    snapshot_source, raw, entry['snapshot_sha256'])
                self.source_key = ident
                self._memory = self.store.load()
                self.live_groups = None
                self.config_session = None
                self.active_result = None
                self._front_in_use = ''
                self._residential_active = False
                self._replace_builder(None)
                self._rule_digest = ''
                self._cancel_delays_locked()
                self._clear_delay_results_locked()
                self._traffic = self._empty_traffic()
                self._next_traffic = 0.0
                self.status = 'imported'
                self.error = ''
                if needs_front:
                    self.notice = '已切换到 {}，请为住宅选择前置节点。'.format(entry['name'])
                    return self._choose_front(entry, new_model)
                self.notice = '已切换到订阅：{}（尚未连接）。'.format(entry['name'])
                return self.state()
            if self.config_session is None:
                return self._fail_closed('当前连接缺少配置会话，已断开本机端口。')
            try:
                builder_factory = self._policy_builder_factory(
                    self.host, new_model, ident, normal_mode=self.mode,
                    normal_front=front if self.mode == 'global' else None,
                    res_config=res_cfg, front_override=chosen)
                result = self._apply_with_memory(
                    self.config_session, builder_factory=builder_factory,
                    base_model=new_model, key=ident, include_defaults=True,
                    required_selection={target_group: chosen} if target_group else None)
                verified_groups = result.groups
            except Exception as exc:
                if isinstance(exc, config_model.ConfigError) and exc.code == 'rollback':
                    return self._fail_closed('切换订阅失败且无法恢复原配置：' + str(exc))
                self._check_core()
                if not self.connected:
                    return self.state()
                try:
                    self.live_groups = self.api.groups()
                    self._update_digest(self.api.rules())
                except Exception:
                    self._check_core(controller_lost=True)
                    if not self.connected:
                        return self.state()
                    return self._fail_closed('切换订阅失败后无法确认原配置，已断开。')
                self.error = '切换订阅失败，已恢复原订阅：' + self._describe_error(exc)
                self.status = 'connected'
                return self.state()
            new_registry = copy.deepcopy(registry)
            new_registry['active_id'] = ident
            save_error = ''
            try:
                self.vault.save(new_registry)
                self.registry = new_registry
            except Exception:
                self.registry = new_registry
                save_error = '订阅已切换，但活动订阅记录写入失败。'
            self.active_id = ident
            self.model = new_model
            self._loaded_snapshot_sha = self._revision(entry)
            self.snapshot = subscriptions.RawSnapshot(
                snapshot_source, raw, entry['snapshot_sha256'])
            self.source_key = ident
            self._memory = self.store.load()
            self.live_groups = verified_groups
            self.active_result = result
            self._front_in_use = front if self.mode == 'global' else ''
            self._residential_active = bool(res_cfg.get('enabled'))
            self._update_digest(result.rules)
            self._cancel_delays_locked()
            self._clear_delay_results_locked()
            self._traffic = self._empty_traffic()
            self._next_traffic = 0.0
            self.error = ''
            if chosen is not None:
                self._memory.setdefault('fronts', {})[ident] = chosen
            self._remember_confirmed(verified_groups, picked=target_group if chosen is not None else None)
            try:
                self._finish_refresh(True)
            except Problem as exc:
                self.error = str(exc)
            if save_error:
                self.error = save_error
            self.status = 'connected'
            self.notice = '已切换到订阅：{}。'.format(entry['name']) if not self.error else ''
            return self.state()

    def delete_subscription(self, ident):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            try:
                registry = self._require_registry()
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            entry = self._entry(ident) if isinstance(ident, str) else None
            if entry is None:
                self.error = '未找到要删除的订阅。'
                return self.state()
            active = ident == self.active_id
            if active and (self.connected or self.host is not None):
                after = self.disconnect()
                if after.get('error'):
                    self.error = '无法安全断开本机端口，未删除订阅：' + after.get('error', '')
                    return self.state()
            new_registry = copy.deepcopy(registry)
            new_registry['subscriptions'] = [
                item for item in new_registry.get('subscriptions', [])
                if item.get('id') != ident]
            if new_registry.get('active_id') == ident:
                new_registry['active_id'] = None
            try:
                self._save_registry_or_cleanup(new_registry, [])
            except Problem as exc:
                self.error = str(exc)
                return self.state()
            if active:
                self.active_id = None
                self.model = None
                self.snapshot = None
                self.source_key = None
                self._loaded_snapshot_sha = ''
                self.live_groups = None
                self.config_session = None
                self.active_result = None
                self._front_in_use = ''
                self._rule_digest = ''
                self._cancel_delays_locked()
                self._clear_delay_results_locked()
                self._traffic = self._empty_traffic()
                self._next_traffic = 0.0
                self.status = 'idle'
            subscription_vault.remove_snapshot_files(self.vault, entry)
            self._forget_selection(ident)
            self.error = ''
            remaining = new_registry.get('subscriptions', [])
            if active:
                self.notice = ('已删除当前订阅并断开本机端口；请选择其他订阅。'
                               if remaining else '已删除最后的订阅，本机配置已清空。')
            else:
                self.notice = '已删除订阅：{}。'.format(entry['name'])
            return self.state()

    def _persist_normal_mode(self, mode):
        try:
            registry = copy.deepcopy(self._require_registry())
            registry['normal_mode'] = mode
            self.vault.save(registry)
            self.registry = registry
            return ''
        except Exception:
            return '模式已生效，但本地设置保存失败。'

    def _apply_live_policy(self, mode, front, key=None, *, res_config=None,
                           front_override=None, persist_residential=False,
                           persist_normal_mode=True, save_front=False,
                           notice_text=None, required_selection=None):
        key = self.source_key if key is None else key
        res_cfg = copy.deepcopy(res_config if res_config is not None
                               else self.residential_config)
        try:
            builder_factory = self._policy_builder_factory(
                self.host, self.model, key, normal_mode=mode,
                normal_front=front if mode == 'global' else None,
                res_config=res_cfg, front_override=front_override)
            result = self._apply_with_memory(
                self.config_session, builder_factory=builder_factory,
                base_model=self.model, key=key,
                required_selection=required_selection,
                persist_config=res_cfg if persist_residential else None)
            groups = result.groups
        except Exception as exc:
            if isinstance(exc, config_model.ConfigError) and exc.code == 'rollback':
                return self._fail_closed('切换模式失败且无法恢复原配置：' + str(exc))
            self._check_core()
            if not self.connected:
                return self.state()
            try:
                self.live_groups = self.api.groups()
                self._update_digest(self.api.rules())
            except Exception:
                self._check_core(controller_lost=True)
                if not self.connected:
                    return self.state()
                return self._fail_closed('切换模式失败后无法确认原配置，已断开。')
            self.error = '切换策略失败，已恢复上次配置：' + self._describe_error(exc)
            self.status = 'connected'
            return self.state()
        self.mode = mode
        self._front_in_use = front if mode == 'global' else ''
        self._residential_active = bool(res_cfg.get('enabled'))
        warnings = []
        if save_front and front:
            self._memory.setdefault('fronts', {})[key] = front
        if persist_residential:
            self.residential_config = res_cfg
        if persist_normal_mode:
            warning = self._persist_normal_mode(mode)
            if warning:
                warnings.append(warning)
        self.live_groups = groups
        self.active_result = result
        self._update_digest(result.rules)
        self._cancel_delays_locked()
        self._clear_delay_results_locked()
        self._traffic = self._empty_traffic()
        self._next_traffic = 0.0
        self.error = ''
        self._remember_confirmed(groups, next(iter(required_selection)) if required_selection
                                 else '' if front_override is not None else None)
        if warnings and not self.error:
            self.error = '；'.join(warnings)
        self.status = 'connected'
        if notice_text:
            self.notice = notice_text
        else:
            label = subscription_policy.MODE_LABELS.get(mode, mode)
            self.notice = '已切换普通模式：{}'.format(label) + (
                '（全局节点 {}）'.format(front) if mode == 'global' else '') + '。'
        return self.state()

    def set_mode(self, mode):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if mode not in subscription_policy.MODES:
                self.error = '普通模式无效。'
                return self.state()
            if self.residential_config.get('enabled'):
                self.error = '住宅开启时普通模式已暂停，请先关闭住宅。'
                return self.state()
            if mode == self.mode:
                self.error = ''
                self.notice = '当前普通模式：{}。'.format(
                    subscription_policy.MODE_LABELS.get(mode, mode))
                return self.state()
            label = subscription_policy.MODE_LABELS.get(mode, mode)
            if self.model is None:
                self.mode = mode
                self.error = self._persist_normal_mode(mode)
                self.notice = '普通模式已设为：{}。'.format(label)
                return self.state()
            front = self._effective_front(
                self.model, self.source_key, self.live_groups if self.connected else None)
            if mode == 'global' and not front:
                self.error = '全局模式需要有效的全局节点，请先导入含节点的订阅。'
                return self.state()
            try:
                residential_policy.PolicyBuilder(
                    self.model, port=1, normal_mode=mode,
                    normal_front=front if mode == 'global' else '',
                    residential_enabled=False, residential_mode='rule',
                    profile=self.residential_config.get('profile'),
                    apps=self.residential_config.get('apps', []),
                    path_validator=self._path_validator).compile(self.model)
            except Exception as exc:
                self.error = '无法切换模式：' + self._describe_error(exc)
                return self.state()
            if self.connected:
                return self._apply_live_policy(
                    mode, front, self.source_key, persist_normal_mode=True,
                    save_front=(mode == 'global'))
            self.mode = mode
            warnings = []
            if mode == 'global' and front:
                self._memory.setdefault('fronts', {})[self.source_key] = front
                if not self._save_memory():
                    warnings.append('节点选择保存失败')
            warning = self._persist_normal_mode(mode)
            if warning:
                warnings.append(warning)
            self.error = '；'.join(warnings)
            self.notice = '普通模式已设为：{}'.format(label) + (
                '（全局节点 {}）'.format(front) if mode == 'global' else '') + '。'
            return self.state()

    def set_front(self, node):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self.model is None:
                self.error = '请先选择订阅。'
                return self.state()
            node = _safe_text(node, config_model.MAX_NAME_LENGTH)
            if node not in self.model.proxy_names():
                self.error = '所选节点不在当前订阅中。'
                return self.state()
            key = self.source_key
            residential_on = bool(self.residential_config.get('enabled'))
            if self.connected and (self.mode == 'global' or residential_on):
                if (not residential_on and node == self._front_in_use
                        and self._remembered_front(key) == node):
                    self.error = ''
                    self.notice = '当前节点为 {}。'.format(node)
                    return self.state()
                return self._apply_live_policy(
                    self.mode, node, key, front_override=node, save_front=True,
                    persist_normal_mode=False,
                    notice_text='已选择节点 {}。'.format(node))
            previous = copy.deepcopy(self._memory)
            self._memory.get('sources', {}).get(key, {}).pop('picked', None)
            self._memory.setdefault('fronts', {})[key] = node
            if not self._save_memory():
                self._memory = previous
                self.error = '节点选择保存失败。'
                return self.state()
            self.error = ''
            self.notice = '已选择节点 {}。'.format(node)
            return self.state()

    # ------------------------------------------------ residential / apps
    def save_residential(self, fields):
        return self._manage_residential('save', fields)

    def _manage_residential(self, operation, fields):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self._residential_error:
                return self._error_result(self._residential_error)
            cfg = copy.deepcopy(self.residential_config)
            entries = residential_policy.profile_entries(cfg)
            # Old save commands edit the selected entry. An explicit empty ID
            # creates a new entry and never inherits credentials.
            data = dict(fields or {})
            key = data.get('profileId', entries[0]['id'] if entries and operation == 'save' else '')
            index = next((i for i, row in enumerate(entries) if row['id'] == key), None)
            if index is None and (operation != 'save' or key != ''):
                return self._error_result('找不到这份住宅配置，请刷新后重试。')
            if operation == 'switch':
                if index == 0:
                    self.error = self.notice = ''
                    return self.state()
                entries.insert(0, entries.pop(index))
                residential_policy.set_profiles(cfg, entries)
                if cfg['enabled']:
                    return self._commit_residential(cfg, switching=True)
                notice = '已选择住宅配置，开启住宅后生效。'
            else:
                if cfg['enabled'] and (index == 0 or not entries):
                    return self._error_result('请先关闭住宅再编辑或删除当前配置。')
                if operation == 'remove':
                    entries.pop(index)
                    notice = '已删除住宅配置。'
                else:
                    previous = entries[index] if index is not None else {}
                    try:
                        name = residential_policy.profile_name(data.get('name', previous.get('name', '')))
                        profile = residential_policy.normalize_profile(data, previous.get('profile'))
                        if profile.get('engine') == 'xray':
                            xray_home.checked_archive()
                    except config_model.ConfigError as exc:
                        return self._error_result(str(exc))
                    row = dict(id=key or secrets.token_hex(16), name=name, profile=profile)
                    if index is None:
                        entries.append(row)
                    else:
                        entries[index] = row
                    notice = '住宅代理配置已加密保存。'
                residential_policy.set_profiles(cfg, entries)
            warning = self._persist_residential_locked(cfg)
            if warning:
                return self._error_result(warning)
            self.error = ''
            self.notice = notice
            return self.state()

    def set_residential(self, enabled=None, mode=None):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self._residential_error:
                self.error = self._residential_error
                return self.state()
            if enabled is not None and not isinstance(enabled, bool):
                self.error = '住宅开关参数无效。'
                return self.state()
            if mode is not None and mode not in ('rule', 'global'):
                self.error = '住宅模式无效。'
                return self.state()
            current = self.residential_config
            new_cfg = copy.deepcopy(current)
            if mode is not None:
                new_cfg['mode'] = mode
            if enabled is not None:
                new_cfg['enabled'] = enabled
            if new_cfg == current:
                self.error = ''
                return self.state()
            return self._commit_residential(new_cfg)

    def _commit_residential(self, new_cfg, *, switching=False):
        """Under the session lock, verify the new chain before committing the selection."""
        current = self.residential_config
        if new_cfg.get('enabled') and not new_cfg.get('profile'):
            self.error = '请先保存住宅代理配置。'
            return self.state()
        if new_cfg.get('enabled') and new_cfg['profile'].get('engine') == 'xray':
            if not self.model or not xray_home.PACKAGE.is_file():
                self.error = '请先放好 Xray 内核包、导入订阅并选择具体节点。'
                return self.state()
        if self.model is not None:
            try:
                residential_policy.PolicyBuilder(
                    self.model, port=1, normal_mode=self.mode,
                    normal_front=self._effective_front(self.model, self.source_key),
                    residential_enabled=bool(new_cfg.get('enabled')),
                    residential_mode=new_cfg.get('mode', 'rule'),
                    follow_selection=self._follow_selection(self.source_key),
                    residential_front=self._residential_front(self.model, self.source_key),
                    profile=new_cfg.get('profile'),
                    apps=new_cfg.get('apps', []),
                    path_validator=self._path_validator).compile(self.model)
            except Exception as exc:
                self.error = self._describe_error(exc)
                return self.state()
        label = '住宅全局' if new_cfg.get('mode', 'rule') == 'global' else '住宅规则'
        if self.connected:
            if not new_cfg.get('enabled'):
                notice = '住宅已关闭，已恢复普通模式：{}。'.format(
                    subscription_policy.MODE_LABELS.get(self.mode, self.mode))
            elif switching:
                notice = '住宅配置已切换，新连接将使用所选出口。'
            elif current.get('enabled'):
                notice = '已切换住宅模式：{}。'.format(label)
            else:
                notice = '住宅已开启（{}），普通模式已暂停。'.format(label)
            front = self._effective_front(self.model, self.source_key)
            return self._apply_live_policy(
                self.mode, front, self.source_key, res_config=new_cfg,
                persist_residential=True, persist_normal_mode=False,
                notice_text=notice)
        warning = self._persist_residential_locked(new_cfg)
        if warning:
            self.error = warning
            return self.state()
        self.error = ''
        if new_cfg.get('enabled'):
            self.notice = '住宅已打开（{}），连接后加载；普通模式将暂停。'.format(label)
        else:
            self.notice = '住宅已关闭；仅住宅应用保持拒绝。'
        return self.state()

    @staticmethod
    def _firefox_profile_message(exc):
        if isinstance(exc, firefox_binding.ProfileError):
            return str(exc) or 'Firefox 个人配置不可用。'
        return 'Firefox 个人配置写入或回读失败。'

    def _firefox_install_readback(self, record, before_prefs, before_user):
        prefs, user, _lock, identity = firefox_binding.files(record['directory'])
        if identity != record['identity']:
            raise firefox_binding.ProfileError('配置目录身份变化，未确认绑定。')
        if prefs.read_bytes() != before_prefs:
            raise firefox_binding.ProfileError('prefs.js 发生变化，未确认绑定。')
        fragment = (b'\n' if record.get('separator') else b'') + firefox_binding.block(record['port'])
        expected = (before_user or b'') + fragment
        if not user.is_file() or user.read_bytes() != expected:
            raise firefox_binding.ProfileError('user.js 受管段回读不一致。')
        if not firefox_binding.matches(record):
            raise firefox_binding.ProfileError('Firefox 绑定回读不一致。')

    def _firefox_remove_readback(self, record, before_prefs, before_user):
        prefs, user, _lock, identity = firefox_binding.files(record['directory'])
        if identity != record['identity']:
            raise firefox_binding.ProfileError('配置目录身份变化，无法确认解绑。')
        fragment = (b'\n' if record.get('separator') else b'') + firefox_binding.block(record['port'])
        expected_user = (before_user or b'').replace(fragment, b'', 1)
        if not expected_user and record.get('created'):
            expected_user = None
        if expected_user is None:
            if user.exists():
                raise firefox_binding.ProfileError('user.js 恢复回读不一致。')
        else:
            if not user.is_file() or user.read_bytes() != expected_user:
                raise firefox_binding.ProfileError('user.js 恢复回读不一致。')
        expected_prefs = firefox_binding.restore_prefs(before_prefs, record)
        if prefs.read_bytes() != expected_prefs:
            raise firefox_binding.ProfileError('prefs.js 恢复回读不一致。')

    def _apply_residential_binding_locked(self, new_cfg, notice):
        if self.connected and self.model is not None:
            front = self._effective_front(self.model, self.source_key)
            state = self._apply_live_policy(
                self.mode, front, self.source_key, res_config=new_cfg,
                persist_residential=True, persist_normal_mode=False,
                notice_text=notice)
            if state.get('error'):
                raise Problem(state['error'])
            return state
        warning = self._persist_residential_locked(new_cfg)
        if warning:
            raise Problem(warning)
        self.error = ''
        self.notice = notice
        return self.state()

    def _bind_firefox_app_locked(self, normalized, existing_app, directory):
        existing_record = self._firefox_record()
        if existing_record is not None:
            if str(existing_record.get('path', '')).casefold() != normalized.casefold():
                self.error = '已绑定另一个 Firefox 个人配置，请先移除原绑定。'
                return self.state()
            chosen = (directory if isinstance(directory, str) and directory.strip()
                      else existing_record.get('directory'))
            try:
                resolved = str(Path(chosen).resolve(strict=True))
            except Exception:
                self.error = '请选择本机 Firefox 个人配置目录。'
                return self.state()
            if os.path.normcase(str(Path(existing_record.get('directory', '')).resolve())) != os.path.normcase(resolved):
                self.error = '请先解除当前 Firefox 个人配置绑定后再更换目录。'
                return self.state()
            if not self._firefox_matches_record(existing_record):
                self.error = 'Firefox 个人配置已被占用或外部修改，未覆盖外部修改。'
                return self.state()
            if not self._ensure_firefox_gate_locked():
                self.error = self._firefox_gate_error or 'Firefox 专用入口不可用。'
                return self.state()
            apps = copy.deepcopy(self.residential_config.get('apps', []))
            replaced = False
            for item in apps:
                if item.get('path', '').casefold() == normalized.casefold():
                    item['policy'] = 'residential'
                    item['adapter'] = residential_policy.FIREFOX_ADAPTER
                    replaced = True
                    break
            if not replaced:
                apps.append({'path': normalized, 'policy': 'residential',
                             'adapter': residential_policy.FIREFOX_ADAPTER})
            new_cfg = copy.deepcopy(self.residential_config)
            new_cfg['apps'] = apps
            new_cfg['firefox'] = copy.deepcopy(existing_record)
            try:
                return self._apply_residential_binding_locked(
                    new_cfg, '已更新 Firefox 仅住宅策略。')
            except (Problem, config_model.ConfigError) as exc:
                self.error = str(exc)
                return self.state()

        if not isinstance(directory, str) or not directory.strip():
            self.error = 'Firefox 仅住宅 IP 请先选择个人配置目录（含 prefs.js）。'
            return self.state()
        raw_dir = directory.strip().strip('"')
        try:
            prefs, user, lock, identity = firefox_binding.files(raw_dir)
            before_prefs = prefs.read_bytes()
            before_user = user.read_bytes() if user.exists() else None
        except (firefox_binding.ProfileError, OSError) as exc:
            self.error = self._firefox_profile_message(exc)
            return self.state()
        resolved_dir = str(user.parent)
        if self._firefox_gate is not None:
            self._stop_firefox_gate_locked()
        if not self._start_firefox_gate_locked(0):
            self.error = self._firefox_gate_error or 'Firefox 专用入口无法启动。'
            return self.state()
        gate_port = self._firefox_gate.port
        record = {
            'directory': resolved_dir, 'port': gate_port, 'identity': [],
            'original': {}, 'created': False, 'separator': False,
            'path': normalized,
        }
        try:
            with firefox_binding.change(record, True):
                self._firefox_install_readback(record, before_prefs, before_user)
                apps = copy.deepcopy(self.residential_config.get('apps', []))
                replaced = False
                for item in apps:
                    if item.get('path', '').casefold() == normalized.casefold():
                        item['policy'] = 'residential'
                        item['adapter'] = residential_policy.FIREFOX_ADAPTER
                        replaced = True
                        break
                if not replaced:
                    apps.append({'path': normalized, 'policy': 'residential',
                                 'adapter': residential_policy.FIREFOX_ADAPTER})
                new_cfg = copy.deepcopy(self.residential_config)
                new_cfg['apps'] = apps
                new_cfg['firefox'] = copy.deepcopy(record)
                self._apply_residential_binding_locked(
                    new_cfg, '已绑定 Firefox 个人配置并保存仅住宅策略。')
        except (firefox_binding.ProfileError, OSError) as exc:
            self._stop_firefox_gate_locked()
            self.error = self._firefox_profile_message(exc)
            return self.state()
        except (Problem, config_model.ConfigError) as exc:
            self._stop_firefox_gate_locked()
            self.error = str(exc)
            return self.state()
        return self.state()

    def _unbind_firefox_app_locked(self, normalized, new_apps, notice):
        record = self._firefox_record()
        if not isinstance(record, dict):
            self.error = 'Firefox 绑定记录缺失，无法安全解绑。'
            return self.state()
        try:
            prefs, user, lock, identity = firefox_binding.files(record['directory'])
            before_prefs = prefs.read_bytes()
            before_user = user.read_bytes() if user.exists() else None
        except (firefox_binding.ProfileError, OSError) as exc:
            self.error = self._firefox_profile_message(exc)
            return self.state()
        old_ctx = self._copy_firefox_ctx(self._firefox_ctx)
        self._revoke_firefox_locked()
        try:
            with firefox_binding.change(record, False):
                self._firefox_remove_readback(record, before_prefs, before_user)
                new_cfg = copy.deepcopy(self.residential_config)
                new_cfg['apps'] = new_apps
                new_cfg['firefox'] = None
                self._apply_residential_binding_locked(new_cfg, notice)
        except (firefox_binding.ProfileError, OSError) as exc:
            self._maybe_rearm_firefox_locked(old_ctx, record)
            self.error = self._firefox_profile_message(exc)
            return self.state()
        except (Problem, config_model.ConfigError) as exc:
            self._maybe_rearm_firefox_locked(old_ctx, record)
            self.error = str(exc)
            return self.state()
        if self._firefox_record() is None:
            self._stop_firefox_gate_locked()
        return self.state()

    def _maybe_rearm_firefox_locked(self, old_ctx, record):
        if (old_ctx is None or not self.connected or self._firefox_cleanup_error
                or not self._firefox_matches_record(record)):
            return False
        if self._firefox_gate is None or not self._firefox_gate.running:
            return False
        return self._rearm_firefox_ctx_locked(old_ctx)

    def save_app(self, path=None, policy='original', directory=None):
        with self._lock:
            if self._tun is not None:
                return self._error_result('请先断开 TUN 再修改应用分流。')
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self._residential_error:
                self.error = self._residential_error
                return self.state()
            if policy not in ('default', 'original', 'residential'):
                self.error = '应用策略无效。'
                return self.state()
            apps = copy.deepcopy(self.residential_config.get('apps', []))
            if policy == 'default':
                try:
                    normalized = residential_policy.normalize_app_path(path)
                except config_model.ConfigError as exc:
                    self.error = str(exc)
                    return self.state()
                existing = next((item for item in apps
                                 if item.get('path', '').casefold() == normalized.casefold()), None)
                if existing is None:
                    self.error = '该应用没有已保存的独立策略。'
                    return self.state()
                kept = [item for item in apps if item is not existing]
                if existing.get('adapter') == residential_policy.FIREFOX_ADAPTER:
                    return self._unbind_firefox_app_locked(
                        normalized, kept, '已移除 Firefox 绑定并恢复个人配置。')
                new_cfg = copy.deepcopy(self.residential_config)
                new_cfg['apps'] = kept
                try:
                    return self._apply_residential_binding_locked(
                        new_cfg, '已移除应用策略，恢复默认分流。')
                except (Problem, config_model.ConfigError) as exc:
                    self.error = str(exc)
                    return self.state()

            try:
                normalized = residential_policy.validate_app_path(
                    path, self._path_validator, require_existing=True)
            except config_model.ConfigError as exc:
                self.error = str(exc)
                return self.state()
            existing = next((item for item in apps
                             if item.get('path', '').casefold() == normalized.casefold()), None)
            if (residential_policy.is_firefox_path(normalized)
                    and policy == 'residential'):
                return self._bind_firefox_app_locked(normalized, existing, directory)
            if (residential_policy.is_firefox_path(normalized)
                    and existing is not None
                    and existing.get('adapter') == residential_policy.FIREFOX_ADAPTER):
                new_apps = []
                for item in apps:
                    if item.get('path', '').casefold() == normalized.casefold():
                        new_apps.append({'path': normalized, 'policy': policy})
                    else:
                        new_apps.append(item)
                return self._unbind_firefox_app_locked(
                    normalized, new_apps, 'Firefox 策略改为原订阅规则，已恢复个人配置。')
            stored_path = existing.get('path', normalized) if existing is not None else normalized
            new_app_entry = {'path': stored_path, 'policy': policy}
            try:
                residential_policy.normalize_apps(
                    apps + [new_app_entry], self._path_validator, require_existing=True)
            except config_model.ConfigError as exc:
                # Replacing an existing entry is checked below after replacement.
                if existing is None:
                    self.error = str(exc)
                    return self.state()
            replaced = False
            new_apps = []
            for item in apps:
                if item.get('path', '').casefold() == normalized.casefold():
                    new_apps.append(new_app_entry)
                    replaced = True
                else:
                    new_apps.append(item)
            if not replaced:
                new_apps.append(new_app_entry)
            try:
                residential_policy.normalize_apps(
                    new_apps, self._path_validator, require_existing=True)
            except config_model.ConfigError as exc:
                self.error = str(exc)
                return self.state()
            new_cfg = copy.deepcopy(self.residential_config)
            new_cfg['apps'] = new_apps
            label = '仅住宅 IP' if policy == 'residential' else '原订阅规则'
            notice = '已保存应用策略：{} → {}。'.format(
                normalized.rsplit('\\', 1)[-1], label)
            try:
                return self._apply_residential_binding_locked(new_cfg, notice)
            except (Problem, config_model.ConfigError) as exc:
                self.error = str(exc)
                return self.state()

    # --------------------------------------------------------------- delays
    def _start_delay_host_locked(self):
        # Only preflight. No policy commit, saved selections, geo data, system
        # proxy takeover, or automatic health probes. Normal ingress stays denied.
        host = self._new_host(0)
        self._delay_host = host
        host.start()
        api = self.api_factory(host) if self.api_factory else core_api.CoreAPI(host, timeout=4.0)
        probe = replace(self.model, rules=['MATCH,REJECT'], sub_rules={}, rule_providers={})
        return subscriptions.ConfigSession(host, api).preflight(probe, delay_only=True).groups

    def _stop_delay_host_locked(self):
        if self._delay_host is None:
            return
        try:
            self._delay_host.stop()
        except Exception:
            # Keep ownership and retry on cancellation, the next run or exit.
            self.error = '临时测速内核清理未完成，请重试或完全退出客户端。'
            self.notice = ''
        else:
            self._delay_host = None

    def _ensure_executor(self):
        if self._executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=self.delay_workers, thread_name_prefix='rh-delay')
        return self._executor

    def _clear_delay_results_locked(self):
        self._delay = {'id': self._delay_id, 'active': False, 'cancelled': False,
                       'total': 0, 'done': 0, 'epoch': self._delay_epoch, 'results': {}}

    def _cancel_delays_locked(self):
        run = self._delay
        if run.get('active'):
            run['active'] = False
            run['cancelled'] = True
            for entry in run.get('results', {}).values():
                if entry.get('state') == 'pending':
                    entry['state'] = 'cancelled'
                    entry['text'] = '已取消'
                    entry['ms'] = 0
        apis = self._delay_apis
        self._delay_apis = []
        for _, api in apis:
            try:
                api.cancel()
            except Exception:
                pass
        for future in self._delay_futures:
            try:
                future.cancel()
            except Exception:
                pass
        self._delay_futures = []
        self._stop_delay_host_locked()

    def _delay_current(self, run_id, epoch):
        return (not self._closed and (self.connected or self._delay_host is not None)
                and self._delay.get('id') == run_id
                and self._delay.get('active')
                and not self._delay.get('cancelled')
                and self._delay.get('epoch') == epoch
                and self._delay_epoch == epoch)

    def _finish_delay_node(self, run_id, node, state, text, ms):
        with self._lock:
            if (self._delay.get('id') != run_id or self._delay.get('cancelled')
                    or self._delay.get('epoch') != self._delay_epoch):
                return
            entry = self._delay.get('results', {}).get(node)
            if isinstance(entry, dict) and entry.get('run') == run_id:
                entry['state'] = state
                entry['text'] = text
                entry['ms'] = int(ms or 0)
            self._diag.log.emit('speed.result', run=run_id, node=diagnostics.clean(node),
                                status=state, message=diagnostics.clean(text), ms=ms)
            self._delay['done'] = int(self._delay.get('done', 0)) + 1
            if self._delay['done'] >= int(self._delay.get('total', 0)):
                self._delay['active'] = False
                if not self._delay.get('quiet'):
                    self.notice = '测速完成，共 {} 项。'.format(self._delay['done'])
                self._stop_delay_host_locked()

    def _delay_worker(self, run_id, epoch, node, url, timeout_ms):
        api = None
        try:
            with self._lock:
                if not self._delay_current(run_id, epoch):
                    return
                host = self.host if self.connected else self._delay_host
                if host is None:
                    self._finish_delay_node(run_id, node, 'cancelled', '已取消', 0)
                    return
                try:
                    if self.api_factory is not None:
                        api = self.api_factory(host)
                    else:
                        api = core_api.CoreAPI(
                            host, timeout=max(2.0, timeout_ms / 1000.0 + 1.0))
                    self._delay_apis.append((run_id, api))
                except Exception:
                    self._finish_delay_node(run_id, node, 'error', '测速失败', 0)
                    return
            try:
                value = api.delay(node, url, timeout_ms)
                result = ('ok', '{} ms'.format(int(round(value))), int(round(value)))
            except core_api.ControllerCancelled:
                result = ('cancelled', '已取消', 0)
            except core_api.ControllerTimeout:
                result = ('timeout', '超时', 0)
            except core_api.ControllerResponseError as exc:
                status = exc.info.get('status')
                label = '内核返回 {}'.format(status) if isinstance(status, int) else '测速失败'
                result = ('error', label, 0)
            except Exception:
                result = ('error', '测速失败', 0)
            with self._lock:
                if api is not None:
                    self._delay_apis = [(rid, item) for rid, item in self._delay_apis
                                        if item is not api]
                if self._delay.get('cancelled') or self._delay.get('epoch') != self._delay_epoch:
                    return
                self._finish_delay_node(run_id, node, result[0], result[1], result[2])
        except Exception:
            with self._lock:
                self._finish_delay_node(run_id, node, 'error', '测速失败', 0)

    def speed(self, cmd):
        """Only allow leaf proxies and the verified generated home outbound."""
        with self._lock:
            self._check_core()
            quiet = cmd.get('auto') is True
            if (not self.model or self._closed or self._recovery_blocked()
                    or (quiet and self._delay.get('active'))):
                return self.state()
            groups = self._group_rows()
            target, _, home_revision = self._home_speed_route(groups)
            home = target if cmd.get('home') is True and target else None
            if (cmd.get('atlasRevision') != self._atlas_revision(groups)
                    and not (home and cmd.get('homeRevision') == home_revision)):
                return self.state()
            known = set(self.model.proxy_names())
            requested = cmd.get('nodes')
            if not isinstance(requested, list):
                return self.state()
            nodes = list(dict.fromkeys(n for n in requested if isinstance(n, str) and n in known))
            if home:
                nodes.insert(0, home)
            if not nodes:
                return self.state()
            return self.delay_start({'nodes': nodes, 'url': SPEED_URL, 'timeoutMs': 5500},
                                    speed=True, quiet=quiet, home=home, revision=home_revision)

    def delay_start(self, cmd, *, speed=False, quiet=False, home=None, revision=None):
        with self._lock:
            self._check_core()
            if self._recovery_blocked():
                return self.state()
            if self._closed or self.model is None:
                self.error = '请先导入并选择订阅。'
                return self.state()
            if self.connected and self.api is None:
                self.error = '当前内核控制接口不可用。'
                return self.state()
            if not self.connected and (self.host is not None or self.core_path is None):
                self.error = '当前无法启动临时测速内核。'
                return self.state()
            url = cmd.get('url')
            if (not isinstance(url, str) or len(url) > 2048
                    or not re.match(r'^https?://', url, re.IGNORECASE)):
                self.error = '测速地址应为 http 或 https 地址。'
                return self.state()
            timeout_ms = cmd.get('timeoutMs', 10000)
            if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not (
                    100 <= timeout_ms <= DELAY_TIMEOUT_MAX_MS):
                self.error = '测速超时时间无效。'
                return self.state()
            known = set(self.model.proxy_names())
            nodes = cmd.get('nodes')
            group_name = None
            if nodes is None:
                group_name = cmd.get('group')
                if not isinstance(group_name, str):
                    self.error = '请选择要测速的策略组或节点。'
                    return self.state()
                group = self.model.groups().get(group_name)
                if not isinstance(group, dict):
                    self.error = '策略组不存在。'
                    return self.state()
                nodes = [m for m in self.model.expected_group_members(group) if m in known]
            if (not isinstance(nodes, list) or not nodes
                    or any(not isinstance(n, str) or not n for n in nodes)):
                self.error = '该策略组没有可测速的节点。'
                return self.state()
            unique = list(dict.fromkeys(nodes))
            if not self.connected and not set(unique).issubset(known):
                self.error = '只能测试当前订阅中的节点。'
                return self.state()
            if len(unique) > config_model.MAX_PROXIES + int(bool(home)):
                self.error = '测速节点数量超过限制。'
                return self.state()
            self._cancel_delays_locked()
            if self._delay_host is not None:
                return self.state()
            try:
                groups = None
                if not self.connected:
                    groups = self._start_delay_host_locked()
                elif group_name is not None:
                    groups = self.api.groups()
                if group_name is not None:
                    # Use the core's actual membership after group filters.
                    members = groups.get(group_name, {}).get('all') or []
                    unique = list(dict.fromkeys(m for m in members if m in known))
                    if not unique:
                        raise Problem('该策略组没有可测速的节点。')
                self._ensure_executor()
            except Exception as exc:
                self.error = '无法开始测速：' + self._describe_error(exc)
                self.notice = ''
                self._stop_delay_host_locked()
                return self.state()
            self._delay_id += 1
            run_id = self._delay_id
            epoch = self._delay_epoch
            self._delay = {
                'id': run_id, 'active': True, 'cancelled': False,
                'speed': speed, 'quiet': quiet, 'home': home, 'revision': revision,
                'total': len(unique), 'done': 0, 'epoch': epoch,
                'results': {node: {'node': node, 'state': 'pending', 'text': '测速中…',
                                   'ms': 0, 'run': run_id} for node in unique},
            }
            try:
                for node in unique:
                    future = self._executor.submit(
                        self._delay_worker, run_id, epoch, node, url, timeout_ms)
                    self._delay_futures.append(future)
            except Exception:
                self.error = '无法提交测速任务。'
                self.notice = ''
                self._cancel_delays_locked()
                return self.state()
            if not quiet:
                self.error = ''
                self.notice = '正在测速 {} 项（并发上限 {}）。'.format(
                    len(unique), self.delay_workers)
            return self.state()

    def delay_cancel(self):
        with self._lock:
            was_active = bool(self._delay.get('active'))
            self._cancel_delays_locked()
            self._delay_epoch += 1
            if was_active:
                self.notice = '已取消测速。'
            return self.state()

    def handle(self, cmd):
        action = cmd.get('action') if isinstance(cmd, dict) else None
        if not isinstance(action, str) or not re.fullmatch('[a-z_]{1,32}', action):
            action = 'invalid'
        if isinstance(cmd, dict) and 'watch' in cmd:
            cmd = dict(cmd)
            self._watch.configure(cmd.pop('watch'))
        start = time.monotonic()
        if action not in ('read', 'delay_status'):
            self._diag.log.emit('action.start', action=action)
        try:
            before = self._watch.before(self, action)
            try:
                result = self._dispatch(cmd)
            finally:
                if action == 'connect':
                    self._watch.seal_opening()
            result = self._watch.after(self, action, before, result)
            if action == 'read' and self._watch.nodes:
                proposal = self._watch.tick(self)
                if proposal:
                    result = self._watch.apply(self, proposal)
        except Exception as exc:
            self._diag.log.emit('action.exception', action=action, error=type(exc).__name__)
            raise
        if action not in ('read', 'delay_status'):
            self._diag.log.emit('action.end', action=action, ms=diagnostics.elapsed(start),
                                error=diagnostics.clean(result.get('error') or ''),
                                status=result.get('status'))
        return result

    def _dispatch(self, cmd):
        if not isinstance(cmd, dict):
            return self._error_result('无效命令。')
        action = cmd.get('action')
        if action in ('diagnose', 'diagnose_cancel', 'diagnose_export'):
            with self._lock:
                if action == 'diagnose':
                    self._check_core()
                    self._diag.start(self)
                elif action == 'diagnose_cancel':
                    self._diag.cancel()
                else:
                    try:
                        self._diag.log.core(self.host)
                        self._diag.exported = '已导出 ' + self._diag.log.export()
                    except Exception as exc:
                        self._diag.exported = '导出失败 · ' + type(exc).__name__
                return self.state()
        if self._diag.active and action in ('speed', 'delay', 'delay_start', 'dashboard_probe'):
            return self._error_result('完整排查正在运行，已暂停其他测速。')
        if action in ('select', 'set_front') and 'atlasRevision' in cmd:
            with self._lock:
                self._check_core()
                if cmd['atlasRevision'] != self._atlas_revision(self._group_rows()):
                    return self._error_result('地图线路已变化，请重新选择。')
                if action == 'set_front':
                    return self.set_front(cmd.get('node'))
                return self.select(cmd.get('group'), cmd.get('node'))
        if action == 'switch_takeover':
            return self.switch_takeover(cmd.get('takeover'), apply_if_idle=cmd.get('applyIfIdle'))
        if action == 'dashboard_probe':
            with self._lock:
                self._check_core()
                route = self._dashboard_route(self._group_rows())
                identify = None
                homes = tuple(self._atlas_dialers())
                if homes:
                    identify = lambda port, domain: self._atlas_identify(route, port, domain)
                directory = getattr(self.host, 'directory', None) if homes else None
                observer = (self.host, homes) if directory and isinstance(self.api, core_api.CoreAPI) else None
                self._dashboard.start(cmd.get('target'), route, identify, cmd.get('url'), directory, observer)
                return self.state()
        if action == 'read':
            return self.read()
        if action == 'import':
            return self.import_local(cmd.get('source'))
        if action in ('add_https', 'sub_add_https'):
            return self.add_https(cmd.get('url'), cmd.get('name'))
        if action in ('refresh', 'sub_refresh'):
            return self.refresh_subscription(cmd.get('id'))
        if action in ('rename', 'sub_rename'):
            return self.rename_subscription(cmd.get('id'), cmd.get('name'))
        if action in ('switch', 'sub_switch'):
            return self.switch_subscription(cmd.get('id'), chosen=cmd.get('front'),
                                            revision=cmd.get('frontRevision'))
        if action in ('delete', 'sub_delete'):
            return self.delete_subscription(cmd.get('id'))
        if action in ('set_mode', 'mode'):
            return self.set_mode(cmd.get('mode'))
        if action in ('set_front',):
            return self.set_front(cmd.get('node'))
        if action in ('switch_residential', 'remove_residential'):
            return self._manage_residential('switch' if action == 'switch_residential' else 'remove', cmd)
        if action in ('save_residential', 'residential_save'):
            return self.save_residential(cmd)
        if action in ('set_residential', 'residential_set'):
            return self.set_residential(cmd.get('enabled'), cmd.get('mode'))
        if action in ('set_residential_mode', 'residential_mode'):
            return self.set_residential(None, cmd.get('mode'))
        if action in ('save_app', 'set_app', 'app_set'):
            return self.save_app(cmd.get('path'), cmd.get('policy', 'original'),
                                 cmd.get('directory'))
        if action in ('remove_app', 'app_remove'):
            return self.save_app(cmd.get('path'), 'default')
        if action == 'connect':
            if cmd.get('takeover') == 'tun' and set(cmd) - {'action', 'takeover', 'port'}:
                return self._error_result('TUN 连接参数无效。')
            return self.connect(cmd.get('port'), cmd.get('takeover', 'local'),
                                apply_if_idle=cmd.get('applyIfIdle'))
        if action == 'disconnect':
            return self.disconnect()
        if action == 'proxy_confirm':
            return self.proxy_confirm()
        if action == 'proxy_cancel':
            return self.proxy_cancel()
        if action in ('repair_system_proxy', 'proxy_repair'):
            return self.repair_system_proxy()
        if action in ('migration_preview', 'migrate_preview'):
            return self.migration_preview()
        if action in ('migration_apply', 'migrate'):
            return self.migration_apply(cmd.get('confirm') is True,
                                        cmd.get('plan_id'))
        if action in ('migration_rollback', 'migrate_rollback'):
            return self.migration_rollback(cmd.get('confirm') is True)
        if action in ('repair_recovery', 'recovery_repair', 'recovery'):
            return self.repair_recovery(cmd.get('mode'), cmd.get('confirm') is True)
        if action == 'select':
            return self.select(cmd.get('group'), cmd.get('node'))
        if action == 'speed':
            return self.speed(cmd)
        if action in ('delay', 'delay_start'):
            return self.delay_start(cmd)
        if action == 'delay_cancel':
            return self.delay_cancel()
        if action == 'delay_status':
            return self.read()
        return self._error_result('未知操作。')

    def close(self):
        with self._lock:
            if self._closed:
                return
            if self._proxy_pending is not None:
                self._proxy_pending = None
            if self.host is not None and (self._proxy_applied or self._proxy_needs_restore):
                try:
                    self._restore_system_proxy_locked('close')
                except Exception:
                    pass
            self._watch.reset()
            self._watch.cancel_opening()
            self._diag.cancel()
            self._diag.log.emit('session.close', proxy=self._proxy_status, pending=self._proxy_needs_restore)
            self._closed = True
            tun_error = self._stop_tun_locked()
            self._cancel_delays_locked()
            host = self.host
            self.host = None
            self.api = None
            self.config_session = None
            self.active_result = None
            self.live_groups = None
            self.connected = False
            self._replace_builder(None)
            self._stop_firefox_gate_locked()
            clear_journal = (not tun_error and (not (self._proxy_applied or self._proxy_needs_restore
                                   or self._proxy_repair_required or self._proxy_record_error))
                             and self.status != 'error')
            executor = self._executor
            self._executor = None
            health_worker = self._watch.worker
        # Let a cancelled backup preflight release its temporary core outside the session lock.
        if health_worker and health_worker.is_alive() and health_worker is not threading.current_thread():
            health_worker.join(timeout=16)
        host_stopped = True
        if host is not None:
            try:
                host.stop()
            except Exception:
                host_stopped = False
        if clear_journal and host_stopped:
            self._journal_clear()
        if executor is not None:
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                executor.shutdown(wait=False)


def default_core_path():
    return HERE.joinpath(*CORE_RELATIVE)


def default_v2_root(data_root=None):
    override = os.environ.get('RH_STANDALONE_V2')
    if override:
        return Path(override)
    base = Path(data_root) if data_root is not None else default_data_root()
    return base.parent / 'v2'


def default_data_root():
    override = os.environ.get('RH_STANDALONE_DATA')
    if override:
        return Path(override)
    base = os.environ.get('LOCALAPPDATA') or str(Path.home())
    return Path(base) / 'RelayHarbor' / 'v3'


def run_protocol(session, stdin=None, stdout=None):
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    try:
        while True:
            line = stdin.readline()
            if not line:
                break
            try:
                cmd = json.loads(line.decode('utf-8'))
            except Exception:
                reply = session._error_result('无效命令。')
            else:
                try:
                    reply = session.handle(cmd)
                except Exception:
                    reply = session._error_result('操作未完成，请检查本机端口和配置后重试。')
            stdout.write(json.dumps(reply, ensure_ascii=False).encode('utf-8') + b'\n')
            stdout.flush()
    finally:
        session.close()


def paired_check(root, names=('XFLTD', '良心云')):
    """Isolate the saved front hops. Never activate either subscription or touch system settings."""
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory
    import routing

    log = diagnostics.Timeline(root)
    with ExitStack() as stack:
        scratch = stack.enter_context(TemporaryDirectory(prefix='RH-Compare-'))
        core_host._restrict_directory(scratch)
        session = StandaloneSession(default_core_path(), data_root=scratch,
                                    v2_root=Path(scratch) / 'empty')
        stack.callback(session.close)
        protector = session.protector
        vault = subscription_vault.Vault(root, protector)
        registry = vault.load()
        session._memory = SelectionStore(root / 'selections.bin', protector).load()
        cfg = residential_policy.ResidentialStore(root / 'residential.bin', protector).load()
        profile = residential_policy.profile_validate_loaded(cfg.get('profile'))
        if not profile or profile['type'] != 'http' or not cfg.get('enabled'):
            return '双线路对照需要已开启的 HTTP 住宅配置。'
        routes = []
        for name in names:
            hits = [e for e in registry['subscriptions'] if e['name'].strip().casefold() == name.casefold()]
            if len(hits) != 1:
                return '未找到唯一的 {} 订阅，未发送测试请求。'.format(name)
            entry = hits[0]
            key = entry['id']
            raw = vault.read_blob(entry['snapshot_file'], subscription_vault.SNAPSHOT_DIR)
            if subscription_vault.sha256_hex(raw) != entry['snapshot_sha256']:
                return name + ' 快照校验失败。'
            model = subscription_vault.normalize_snapshot(raw, entry, vault)
            front = session._residential_front(model, key)
            nodes = list(model.proxies)
            for provider in model.proxy_providers.values():
                nodes.extend(provider.get('payload', []))
            matches = [node for node in nodes if node.get('name') == front]
            if not session._follow_selection(key) or len(matches) != 1 or matches[0].get('dialer-proxy'):
                return name + ' 没有可确认的固定单节点，未自动替换。'
            node = matches[0]
            # Include just the selected node, with the original DNS and hosts. No
            # automatic selectors, URL health checks, TUN or external listeners.
            data = {'proxies': [node], 'rules': ['MATCH,REJECT']}
            if model.dns is not None:
                data['dns'] = model.dns
            if model.hosts is not None:
                data['hosts'] = model.hosts
            minimal = config_model.normalize(data, allow_geo=True)
            host = session._new_host(0)
            host.timeline = log
            stack.callback(host.stop)
            host.start()
            subscriptions._stage_geo(host, minimal)
            bridge = xray_home.Home(front, None, residential_policy._free_loopback_port(
                [host.port, host.control_port, profile['port']]))
            payload = routing.compile_subscription(minimal, host.port)
            payload['proxy-groups'] = [dict(name='GLOBAL', type='select', proxies=['REJECT'])]
            payload['listeners'] = [bridge.listener()]
            api = core_api.CoreAPI(host)
            api.load_config(payload)
            if core_host._loopback_listener_pid(bridge.upstream) != host.pid:
                return name + ' 本机监听归属校验失败。'
            log.emit('pair.front', pid=host.pid, label=name, front=diagnostics.clean(front),
                     protocol=node['type'], server=node['server'], port=node['port'])
            routes.append(dict(name=name, host=host, bridge=bridge, front=front, protocol=node['type']))
        return diagnostics.compare_fronts(routes, profile, log)


def quick_check(root):
    """Read the saved route once. All writes except the timeline go to a private temp session."""
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix='RH-Check-') as scratch:
        core_host._restrict_directory(scratch)
        s = StandaloneSession(default_core_path(), data_root=scratch, v2_root=Path(scratch) / 'empty')
        try:
            s._diagnostic_only = True
            s._diag = diagnostics.Diagnostics(root)
            s._dashboard.log = s._diag.log
            s._boot_registry(source=root)
            if not s.model or s.error:
                return s.error or '未找到可用的已保存订阅。'
            cfg = residential_policy.ResidentialStore(root / 'residential.bin', s.protector).load()
            profile = cfg.get('profile') or {}
            if not cfg.get('enabled') or profile.get('type') != 'http':
                return '独立检查仅使用已开启的 HTTP 住宅。'
            if cfg.get('firefox'):
                return '已绑定 Firefox，请在主程序内排查，以免占用专用端口。'
            front = s._residential_front()
            if not s._follow_selection(s.source_key) or front not in s.model.proxy_names():
                return '没有已保存的固定前置，已停止。'
            s.residential_config = cfg
            state = s.handle(dict(action='connect', port=0, takeover='local'))
            if not state['connected']:
                return state.get('error') or '临时内核启动失败。'
            s.handle(dict(action='diagnose'))
            if s._diag.worker:
                s._diag.worker.join(240)
                if s._diag.active:
                    s._diag.cancel()
                    return '检查超时，已保留阶段日志。'
            note = s._diag.log.issue or str(s._diag.log.directory)
            head = '{} · {} · {} · 独立检查（临时端口）'.format(
                front, profile.get('engine', 'mihomo'), cfg.get('mode'))
            return head + '\n\n' + s._diag.report + '\n\n' + note
        finally:
            s.close()


def main():
    data_root = default_data_root()
    if sys.argv[1:] in (['--check-home'], ['--compare-home']):
        try:
            text = paired_check(data_root) if sys.argv[1] == '--compare-home' else quick_check(data_root)
        except Exception as exc:
            text = '独立检查未完成 · ' + type(exc).__name__
        sys.stdout.buffer.write(json.dumps(text, ensure_ascii=False).encode('utf8') + b'\n')
        return
    session = StandaloneSession(
        default_core_path(), CORE_SHA256, CORE_VERSION, data_root=data_root)
    run_protocol(session)


if __name__ == '__main__':
    main()
