"""Read-only v2 preview and confirmed atomic v2 -> v3 migration.

The legacy v2 directory is never modified. The v3 migration is a small
protected transaction with an idempotency marker and resumable staging files.
Firefox uses the legacy marker already present in the selected profile; no
second managed block is ever inserted.
"""
import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import secrets
from tempfile import NamedTemporaryFile

import firefox_binding
import residential_policy
import subscription_vault

MIGRATION_VERSION = 1
MARKER_NAME = 'migration.bin'
STAGING_PREFIX = '.migration-staging-'
V3_TARGET_FILES = ('residential.bin', 'subscriptions.bin')
LEGACY_DENY_MARKERS = (
    b'// RelayHarbor deny BEGIN',
    b'// RelayHarbor deny END',
    b'RH_Only_Deny',
)


class MigrationError(Exception):
    pass


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def has_v2(v2_root):
    try:
        return (Path(v2_root) / 'state.bin').is_file()
    except OSError:
        return False


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _hash_tree(root, *, limit=2000):
    root = Path(root)
    if not root.is_dir():
        raise MigrationError('旧版 v2 数据目录不存在。')
    if root.is_symlink():
        raise MigrationError('旧版 v2 数据目录不能是符号链接。')
    files = {}
    count = 0
    for current, dirs, names in os.walk(str(root), followlinks=False):
        dirs.sort()
        names.sort()
        for name in names:
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise MigrationError('旧版 v2 数据目录包含符号链接，未处理。')
            if not path.is_file():
                raise MigrationError('旧版 v2 数据包含不支持的条目。')
            count += 1
            if count > limit:
                raise MigrationError('旧版 v2 数据文件数量超过限制。')
            try:
                data = path.read_bytes()
            except OSError:
                raise MigrationError('无法读取旧版 v2 数据文件。') from None
            files[rel] = {'sha256': _sha(data), 'size': len(data)}
    return files


def _read_limited(path, limit=4 * 1024 * 1024):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        return None
    try:
        with path.open('rb') as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    if len(data) > limit:
        return None
    return data


def _scan_legacy_deny(legacy_verge, v2_root=None):
    result = {'checked': False, 'detected': False, 'files': [],
              'note': '未指定旧版运行配置目录；旧版拒绝段保留在原处，请先在旧版移除。'}
    candidates = []
    if legacy_verge:
        path = Path(legacy_verge)
        if path.is_dir():
            candidates.extend([path / 'profiles' / 'Script.js', path / 'clash-verge.yaml'])
        elif path.is_file():
            candidates.append(path)
    if v2_root is not None:
        base = Path(v2_root)
        for name in ('Script.js', 'clash-verge.yaml', 'profiles/Script.js'):
            candidates.append(base / name)
    for candidate in candidates:
        data = _read_limited(candidate)
        if data is None:
            continue
        result['checked'] = True
        if any(marker in data for marker in LEGACY_DENY_MARKERS):
            result['detected'] = True
            name = candidate.name
            if name not in result['files']:
                result['files'].append(name)
    if result['detected']:
        result['note'] = '检测到旧版残留拒绝段；迁移不会修改旧版文件，请先在旧版解除并回读。'
    elif result['checked']:
        result['note'] = '已只读检查旧版运行配置，未发现旧拒绝段标记。'
    return result


def _diagnostics_only(entry):
    # The session opens its timeline before preview. Neither migration nor
    # rollback writes these logs. Keep blocking unknown files and redirects.
    if (entry.name != 'diagnostics' or entry.is_symlink()
            or getattr(entry, 'is_junction', lambda: False)() or not entry.is_dir()):
        return False
    return all(not item.is_symlink() and item.is_file() and re.fullmatch(
        r'trace-\d{20}-[0-9a-f]{12}\.jsonl|Report-\d{8}-\d{6}-[0-9a-f]{6}\.zip',
        item.name) for item in entry.iterdir())


def _check_v3_empty(v3_root):
    root = Path(v3_root)
    if not root.exists():
        return True, []
    if root.is_symlink() or not root.is_dir():
        return False, ['v3 数据路径不可用。']
    existing = []
    for entry in sorted(root.iterdir()):
        if _diagnostics_only(entry):
            continue
        if entry.name.startswith(STAGING_PREFIX) and entry.is_dir() and not entry.is_symlink():
            # Leftovers from a crash before the marker are ours and can be cleaned.
            continue
        existing.append(entry.name + ('/' if entry.is_dir() else ''))
    return not existing, existing


def _load_marker(v3_root, protector):
    path = Path(v3_root) / MARKER_NAME
    if not path.is_file():
        return None
    if path.is_symlink():
        raise MigrationError('v3 迁移记录不能是符号链接。')
    try:
        value = json.loads(protector(path.read_bytes(), True).decode('utf-8'))
        if not isinstance(value, dict):
            raise ValueError()
    except Exception:
        raise MigrationError('v3 迁移记录损坏或属于其他账户，未覆盖。') from None
    return _validate_marker(value)


def _validate_marker(value):
    if not isinstance(value, dict) or value.get('version') != MIGRATION_VERSION:
        raise MigrationError('v3 迁移记录格式无效。')
    if value.get('status') not in ('applying', 'complete'):
        raise MigrationError('v3 迁移记录状态无效。')
    plan_id = value.get('plan_id')
    if not isinstance(plan_id, str) or not re.fullmatch(r'[0-9a-f]{64}', plan_id):
        raise MigrationError('v3 迁移标识无效。')
    source = value.get('source')
    if not isinstance(source, dict) or not source:
        raise MigrationError('v3 迁移来源记录无效。')
    clean_source = {}
    for rel, item in source.items():
        if (not isinstance(rel, str) or not rel or '..' in Path(rel).parts
                or not isinstance(item, dict)):
            raise MigrationError('v3 迁移来源记录无效。')
        digest = item.get('sha256')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise MigrationError('v3 迁移来源记录无效。')
        clean_source[rel] = digest
    files = value.get('files')
    if not isinstance(files, dict) or set(files) != set(V3_TARGET_FILES):
        raise MigrationError('v3 迁移文件记录无效。')
    for name, digest in files.items():
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise MigrationError('v3 迁移文件记录无效。')
    return {
        'version': MIGRATION_VERSION,
        'status': value['status'],
        'plan_id': plan_id,
        'source': clean_source,
        'files': dict(files),
        'created_at': value.get('created_at') if isinstance(value.get('created_at'), str) else '',
        'updated_at': value.get('updated_at') if isinstance(value.get('updated_at'), str) else '',
        'summary': copy.deepcopy(value.get('summary')) if isinstance(value.get('summary'), dict) else {},
    }


def _write_protected_atomic(path, obj, protector):
    path = Path(path)
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True).encode('utf-8')
    try:
        protected = protector(raw, False)
    except Exception:
        raise MigrationError('无法加密迁移记录。') from None
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(dir=str(path.parent), delete=False) as handle:
            temp = Path(handle.name)
            handle.write(protected)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp), str(path))
        temp = None
    except Exception:
        raise MigrationError('无法写入迁移记录。') from None
    finally:
        if temp is not None:
            try:
                temp.unlink()
            except OSError:
                pass


def _validate_v2_record(raw, path_validator):
    blockers = []
    warnings = []
    if not isinstance(raw, dict) or raw.get('version') != 1:
        return None, ['旧版 v2 状态格式或版本不受支持。'], warnings
    mode = raw.get('mode', 'rule')
    if mode not in ('rule', 'global'):
        blockers.append('旧版 v2 模式无效。')
        mode = 'rule'
    enabled = raw.get('enabled', False)
    if not isinstance(enabled, bool):
        blockers.append('旧版 v2 住宅开关无效。')
        enabled = False
    profile = None
    raw_profile = raw.get('profile')
    if raw_profile is not None:
        try:
            profile = residential_policy.normalize_profile(raw_profile, None)
        except residential_policy.config_model.ConfigError as exc:
            blockers.append('旧住宅代理配置无效：' + str(exc))
    if enabled and profile is None:
        blockers.append('旧版住宅已开启但缺少住宅代理配置。')
    apps_raw = raw.get('apps', [])
    if not isinstance(apps_raw, list) or len(apps_raw) > 500:
        return None, ['旧版应用策略列表格式无效。'], warnings
    valid_apps = []
    firefox_apps = []
    seen = set()
    for index, item in enumerate(apps_raw):
        if not isinstance(item, dict):
            blockers.append('旧版应用策略项无效。')
            continue
        policy = item.get('policy')
        if policy not in ('original', 'residential'):
            blockers.append('旧版应用策略类型无效。')
            continue
        try:
            path = residential_policy.normalize_app_path(item.get('path'))
        except residential_policy.config_model.ConfigError:
            blockers.append('旧版应用路径格式无效。')
            continue
        key = path.casefold()
        if key in seen:
            blockers.append('旧版存在重复应用路径策略。')
            continue
        seen.add(key)
        adapter = item.get('adapter')
        is_ff = adapter == residential_policy.FIREFOX_ADAPTER
        if is_ff:
            if policy != 'residential' or not residential_policy.is_firefox_path(path):
                blockers.append('旧版 Firefox 绑定策略不一致。')
                continue
            if not path_validator(path):
                blockers.append('Firefox 程序路径不存在或不可用，无法安全接管绑定。')
                continue
            firefox_apps.append({'path': path, 'policy': 'residential',
                                 'adapter': residential_policy.FIREFOX_ADAPTER})
            valid_apps.append(True)
            continue
        if adapter not in (None, '', 'process'):
            blockers.append('旧版应用适配器类型不受支持。')
            continue
        if residential_policy.is_firefox_path(path) and policy == 'residential':
            blockers.append('Firefox 仅住宅策略缺少旧绑定记录。')
            continue
        if not path_validator(path):
            warnings.append({'code': 'missing_app', 'name': Path(path).name,
                             'message': '应用路径不存在，未迁移该单独策略。'})
            continue
        valid_apps.append({'path': path, 'policy': policy})
    if len(firefox_apps) > 1:
        blockers.append('旧版包含多个 Firefox 个人配置绑定，无法安全迁移。')
    raw_ff = raw.get('firefox')
    firefox_v3 = None
    preview_ff = None
    if bool(raw_ff) != bool(firefox_apps):
        blockers.append('旧版 Firefox 绑定记录与应用策略不一致。')
    elif raw_ff is not None:
        if not isinstance(raw_ff, dict):
            blockers.append('旧版 Firefox 绑定记录损坏。')
        else:
            app = firefox_apps[0]
            candidate = {
                'directory': raw_ff.get('directory'),
                'port': raw_ff.get('port'),
                'identity': raw_ff.get('identity'),
                'original': raw_ff.get('original'),
                'created': raw_ff.get('created'),
                'separator': raw_ff.get('separator'),
                'path': app['path'],
            }
            try:
                residential_policy._check_firefox_record(candidate, [app])
            except Exception:
                blockers.append('旧版 Firefox 绑定记录字段无效。')
            else:
                try:
                    prefs, user, lock, identity = firefox_binding.files(candidate['directory'])
                    data = user.read_bytes() if user.exists() else b''
                    fragment = ((b'\n' if candidate.get('separator') else b'')
                                + firefox_binding.block(candidate['port']))
                    if (not firefox_binding.matches(candidate)
                            or data.count(fragment) != 1
                            or data.count(firefox_binding.START) != 1
                            or data.count(firefox_binding.END) != 1):
                        blockers.append('旧版 Firefox 标记与绑定记录不一致或已被外部修改，未迁移。')
                    else:
                        firefox_v3 = copy.deepcopy(candidate)
                        preview_ff = {
                            'bound': True, 'directory': candidate['directory'],
                            'directoryName': Path(candidate['directory']).name,
                            'port': candidate['port'],
                            'restore': 'adopt_existing_marker',
                            'profileLockPresent': lock.exists(),
                        }
                except (firefox_binding.ProfileError, OSError, ValueError, TypeError):
                    blockers.append('旧版 Firefox 个人配置目录不可用。')
    merged_apps = [a for a in valid_apps if isinstance(a, dict)] + firefox_apps
    return {
        'profile': profile,
        'enabled': enabled,
        'mode': mode,
        'normal_mode': 'rule',
        'apps': merged_apps,
        'firefox': firefox_v3,
        'firefox_preview': preview_ff,
    }, blockers, warnings


def _build_plan(v2_root, v3_root, protector, *, path_validator=None,
                legacy_verge=None):
    v2_root = Path(v2_root)
    v3_root = Path(v3_root)
    validator = path_validator or (lambda p: Path(p).is_file())
    blockers = []
    warnings = []
    if not v2_root.is_dir() or v2_root.is_symlink():
        raise MigrationError('旧版 v2 数据目录不存在或不可用。')
    try:
        source_files = _hash_tree(v2_root)
    except MigrationError as exc:
        return None, {'ok': False, 'available': False, 'blockers': [str(exc)],
                      'warnings': [], 'source_hashes': {}, 'legacy_deny': _scan_legacy_deny(legacy_verge, v2_root)}
    state_path = v2_root / 'state.bin'
    state_bytes = _read_limited(state_path)
    if state_bytes is None:
        blockers.append('未找到或无法读取旧版 v2 state.bin。')
        raw = None
    else:
        try:
            raw = json.loads(protector(state_bytes, True).decode('utf-8'))
        except Exception:
            blockers.append('旧版 v2 状态无法解密、损坏或属于其他账户；未修改任何数据。')
            raw = None
    if (v2_root / 'applying').exists():
        blockers.append('旧版 v2 存在未完成的 applying 事务标记，请先用旧版恢复后再迁移。')
    target = None
    if raw is not None:
        target, extra_blockers, extra_warnings = _validate_v2_record(raw, validator)
        blockers.extend(extra_blockers)
        warnings.extend(extra_warnings)
    migrated_status = None
    already = False
    marker = None
    try:
        marker = _load_marker(v3_root, protector)
    except MigrationError as exc:
        blockers.append(str(exc))
    if marker is None:
        empty, existing = _check_v3_empty(v3_root)
        if not empty:
            blockers.append('v3 已有配置或缓存数据，未覆盖：' + '、'.join(existing))
    elif marker['status'] == 'complete':
        migrated_status = 'complete'
        valid = _verify_marker_files(v3_root, marker)
        if not valid:
            blockers.append('v3 迁移记录存在但文件不完整或被修改，未覆盖。')
    else:
        migrated_status = 'applying'
    legacy = _scan_legacy_deny(legacy_verge, v2_root)
    if legacy.get('detected'):
        warnings.append({'code': 'legacy_deny', 'message': legacy['note']})
    if raw is not None:
        warnings.append({'code': 'subscription_reselect',
                         'message': '旧版 Verge 私有订阅不会读取；请在 v3 显式导入订阅并重新选择前置。'})
    if target and (target.get('firefox_preview') or {}).get('profileLockPresent'):
        warnings.append({'code': 'firefox_lock_present',
                         'message': 'Firefox 个人配置目录存在 parent.lock；迁移时会再次确认占用。'})
    # Build v3 target summary for preview and plan.
    internal = None
    profile_public = None
    v3_apps_public = []
    if target is not None:
        profile = target['profile']
        profile_public = residential_policy.profile_public(profile)
        config = residential_policy.empty_config()
        config['profile'] = copy.deepcopy(profile)
        config['enabled'] = bool(target['enabled'])
        config['mode'] = target['mode']
        config['apps'] = copy.deepcopy(target['apps'])
        config['firefox'] = copy.deepcopy(target['firefox'])
        internal = {
            'config': config,
            'normal_mode': target['normal_mode'],
            'source_files': source_files,
            'profile_public': profile_public,
            'apps': copy.deepcopy(target['apps']),
            'firefox': copy.deepcopy(target['firefox_preview']),
        }
        for app in target['apps']:
            row = {'name': Path(app['path']).name, 'path': app['path'],
                   'policy': app['policy'],
                   'adapter': app.get('adapter', '')}
            v3_apps_public.append(row)
    plan_id = None
    if internal is not None:
        plan_basis = json.dumps({
            'source': source_files,
            'config': internal['config'],
            'normal_mode': internal['normal_mode'],
        }, ensure_ascii=False, sort_keys=True).encode('utf-8')
        plan_id = _sha(plan_basis)
    if marker is not None and marker['status'] == 'complete':
        if (plan_id is None or marker.get('plan_id') != plan_id
                or not _verify_marker_files(v3_root, marker)):
            message = 'v3 已有其他迁移记录或文件已变化，未覆盖。'
            if message not in blockers:
                blockers.append(message)
    public = {
        'ok': not blockers,
        'available': True,
        'already_migrated': bool(migrated_status == 'complete'
                                 and marker and marker.get('plan_id') == plan_id),
        'status': migrated_status or 'none',
        'plan_id': plan_id or '',
        'source': {
            'format': 'v2', 'version': 1,
            'files': source_files,
            'state_sha256': source_files.get('state.bin', {}).get('sha256', ''),
        },
        'target': {
            'profile': profile_public,
            'residential': {
                'enabled': bool(target['enabled']) if target else False,
                'mode': target['mode'] if target else 'rule',
            },
            'normal_mode': target['normal_mode'] if target else 'rule',
            'apps': v3_apps_public,
            'apps_count': len(v3_apps_public),
            'firefox': target.get('firefox_preview') if target else None,
        },
        'legacy_deny': legacy,
        'warnings': warnings,
        'blockers': blockers,
    }
    return internal, public


def preview(v2_root, v3_root, protector, *, path_validator=None,
            legacy_verge=None):
    _, public = _build_plan(v2_root, v3_root, protector,
                            path_validator=path_validator,
                            legacy_verge=legacy_verge)
    return public


def _verify_firefox_marker(ff):
    try:
        prefs, user, lock, identity = firefox_binding.files(ff['directory'])
        if identity != ff.get('identity'):
            return False
        data = user.read_bytes() if user.exists() else b''
        fragment = ((b'\n' if ff.get('separator') else b'')
                    + firefox_binding.block(ff['port']))
        return (firefox_binding.matches(ff)
                and data.count(fragment) == 1
                and data.count(firefox_binding.START) == 1
                and data.count(firefox_binding.END) == 1)
    except Exception:
        return False


def _port_bind_available(port):
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            exclusive = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)
            if exclusive is not None:
                sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            sock.bind(('127.0.0.1', int(port)))
        return True
    except Exception:
        return False


def _verify_marker_files(v3_root, marker):
    v3_root = Path(v3_root)
    for name in V3_TARGET_FILES:
        path = v3_root / name
        try:
            data = path.read_bytes()
        except OSError:
            return False
        if _sha(data) != marker['files'].get(name):
            return False
    try:
        residential_policy.ResidentialStore(
            v3_root / 'residential.bin', lambda data, decrypt=False: data)
        # Real decryption is checked by apply/resume with the supplied protector.
    except Exception:
        return False
    return True


def _verify_live_against_marker(v3_root, marker):
    v3_root = Path(v3_root)
    for name in V3_TARGET_FILES:
        path = v3_root / name
        if not path.exists():
            continue
        if path.is_symlink() or not path.is_file():
            return False
        if _sha(path.read_bytes()) != marker['files'].get(name):
            return False
    return True


def _verify_decrypted(v3_root, protector, expected_config, expected_normal_mode):
    try:
        cfg = residential_policy.ResidentialStore(
            Path(v3_root) / 'residential.bin', protector).load()
        registry = subscription_vault.Vault(Path(v3_root), protector).load()
    except Exception:
        return False
    return (json.dumps(cfg, ensure_ascii=False, sort_keys=True)
            == json.dumps(expected_config, ensure_ascii=False, sort_keys=True)
            and registry.get('normal_mode') == expected_normal_mode
            and registry.get('active_id') is None
            and registry.get('subscriptions') == [])


def _cleanup_staging(v3_root):
    root = Path(v3_root)
    if not root.is_dir():
        return
    for entry in root.iterdir():
        if entry.name.startswith(STAGING_PREFIX) and entry.is_dir() and not entry.is_symlink():
            try:
                shutil.rmtree(str(entry))
            except OSError:
                pass


def _remove_created_targets(v3_root, marker, protector):
    root = Path(v3_root)
    current = _load_marker(root, protector)
    if (not current or current['plan_id'] != marker['plan_id'] or
            current['files'] != marker['files'] or not _verify_live_against_marker(root, current)):
        return
    for name in V3_TARGET_FILES:
        path = root / name
        if path.is_file() and not path.is_symlink():
            path.unlink()
    (root / MARKER_NAME).unlink()


def apply_migration(v2_root, v3_root, protector, *, confirm=False,
                    path_validator=None, legacy_verge=None, exclusive=None,
                    expected_plan=None, _fault=None):
    if confirm is not True:
        raise MigrationError('需要用户明确确认后才能执行迁移。')
    v2_root = Path(v2_root)
    v3_root = Path(v3_root)
    internal, public = _build_plan(v2_root, v3_root, protector,
                                   path_validator=path_validator,
                                   legacy_verge=legacy_verge)
    if not public['ok']:
        raise MigrationError('；'.join(public['blockers']))
    if expected_plan is not None and internal is None:
        raise MigrationError('缺少可用的迁移计划。')
    if expected_plan is not None and expected_plan != public['plan_id']:
        raise MigrationError('v2 数据在预览后发生变化，请重新预览。')
    if internal is None:
        raise MigrationError('旧版 v2 状态无效。')
    marker = _load_marker(v3_root, protector)
    if marker is not None and marker['status'] == 'complete':
        if marker['plan_id'] == public['plan_id'] and _verify_marker_files(v3_root, marker):
            return {
                'ok': True, 'already_migrated': True, 'plan_id': public['plan_id'],
                'marker': public_summary_marker(marker),
                'target': public['target'],
            }
        raise MigrationError('v3 已有其他配置或迁移记录，未覆盖。')
    if marker is not None and marker['status'] == 'applying':
        if marker['plan_id'] != public['plan_id']:
            raise MigrationError('v3 存在其他中断迁移记录，未覆盖。')
        if not _verify_live_against_marker(v3_root, marker):
            raise MigrationError('v3 中断迁移文件已被修改，未覆盖。')
    if marker is None:
        empty, existing = _check_v3_empty(v3_root)
        if not empty:
            raise MigrationError('v3 已有数据，未覆盖：' + '、'.join(existing))
    # Before writing, ensure legacy v2 hashes still match the preview source.
    current_source = _hash_tree(v2_root)
    source_digests = {k: v['sha256'] for k, v in internal['source_files'].items()}
    if {k: v['sha256'] for k, v in current_source.items()} != source_digests:
        raise MigrationError('旧版 v2 数据在预览后发生变化，请重新预览。')
    config = copy.deepcopy(internal['config'])
    registry = subscription_vault.Vault(v3_root, protector).empty()
    registry['normal_mode'] = internal['normal_mode']
    # Check profile occupancy/readback before staging, using the legacy binding.
    ff = config.get('firefox')
    lock_context = None
    if isinstance(ff, dict):
        try:
            prefs, user, lock, identity = firefox_binding.files(ff['directory'])
        except firefox_binding.ProfileError as exc:
            raise MigrationError(str(exc)) from None
        if identity != ff.get('identity'):
            raise MigrationError('Firefox 个人配置目录身份变化，未迁移。')
        exclusive_fn = exclusive or firefox_binding.exclusive
        try:
            entered = exclusive_fn(lock)
            entered.__enter__()
            lock_context = entered
        except firefox_binding.ProfileError:
            raise MigrationError('Firefox 个人配置正在使用，请先完全退出后再迁移。') from None
        except Exception:
            raise MigrationError('Firefox 个人配置正在使用或无法锁定，未迁移。') from None
    stage = None
    marker_record = None
    try:
        if isinstance(ff, dict):
            if not _verify_firefox_marker(ff):
                raise MigrationError('Firefox 个人配置标记在预览后发生变化，未迁移。')
            if not _port_bind_available(ff['port']):
                raise MigrationError('旧版 Firefox 专用入口端口仍被占用，请先退出旧版助手后再迁移。')
        if not v3_root.exists():
            v3_root.mkdir(parents=True, exist_ok=True)
        _cleanup_staging(v3_root)
        if _fault:
            _fault('before_stage')
        token = secrets.token_hex(8)
        stage = v3_root / (STAGING_PREFIX + token)
        stage.mkdir()
        residential_policy.ResidentialStore(
            stage / 'residential.bin', protector).save(config)
        subscription_vault.Vault(stage, protector).save(registry)
        if _fault:
            _fault('after_stage')
        # Verify staged records decrypt and equal the requested migration.
        staged_cfg = residential_policy.ResidentialStore(
            stage / 'residential.bin', protector).load()
        staged_vault = subscription_vault.Vault(stage, protector).load()
        if (json.dumps(staged_cfg, ensure_ascii=False, sort_keys=True)
                != json.dumps(config, ensure_ascii=False, sort_keys=True)
                or staged_vault.get('normal_mode') != internal['normal_mode']
                or staged_vault.get('subscriptions') != []):
            raise MigrationError('迁移暂存文件回读不一致。')
        # DPAPI is randomized. Keep the verified ciphertext of already
        # published targets so another interruption still matches the marker.
        if marker:
            for name in V3_TARGET_FILES:
                target = v3_root / name
                if target.is_file() and not target.is_symlink():
                    previous = target.read_bytes()
                    if _sha(previous) != marker['files'][name]:
                        raise MigrationError('中断迁移的目标文件已被修改。')
                    (stage / name).write_bytes(previous)
        files_sha = {
            name: _sha((stage / name).read_bytes()) for name in V3_TARGET_FILES
        }
        marker_record = {
            'version': MIGRATION_VERSION,
            'status': 'applying',
            'plan_id': public['plan_id'],
            'source': {rel: {'sha256': digest, 'size': internal['source_files'][rel].get('size', 0)}
                       for rel, digest in source_digests.items()},
            'files': files_sha,
            'created_at': now_iso(),
            'updated_at': now_iso(),
            'summary': {'profile': bool(config.get('profile')),
                        'apps': len(config.get('apps', [])),
                        'firefox': bool(config.get('firefox')),
                        'enabled': bool(config.get('enabled')),
                        'mode': config.get('mode', 'rule')},
        }
        if marker is None:
            if not _check_v3_empty(v3_root)[0]:
                raise MigrationError('暂存期间 v3 数据已变化，未覆盖。')
        elif _load_marker(v3_root, protector) != marker or not _verify_live_against_marker(v3_root, marker):
            raise MigrationError('中断记录或 v3 数据已变化，未覆盖。')
        _write_protected_atomic(v3_root / MARKER_NAME, marker_record, protector)
        if _fault:
            _fault('after_marker')
        def publish(name):
            destination = v3_root / name
            if destination.exists() or destination.is_symlink():
                if (not marker or destination.is_symlink() or
                        _sha(destination.read_bytes()) != marker['files'][name]):
                    raise MigrationError('提交期间 v3 目标发生变化，未覆盖。')
            os.replace(stage / name, destination)
        publish('residential.bin')
        if _fault:
            _fault('after_residential')
        publish('subscriptions.bin')
        if _fault:
            _fault('after_subscriptions')
        # Verify live decrypted values before marking complete.
        if not _verify_decrypted(v3_root, protector, config, internal['normal_mode']):
            raise MigrationError('迁移提交回读不一致。')
        marker_record['status'] = 'complete'
        marker_record['updated_at'] = now_iso()
        _write_protected_atomic(v3_root / MARKER_NAME, marker_record, protector)
        if _fault:
            _fault('after_complete')
        after_hashes = _hash_tree(v2_root)
        if {k: v['sha256'] for k, v in after_hashes.items()} != source_digests:
            raise MigrationError('迁移期间旧版 v2 数据发生变化，已保留迁移标记供检查。')
        try:
            shutil.rmtree(str(stage))
        except OSError:
            pass
        return {
            'ok': True, 'already_migrated': False, 'plan_id': public['plan_id'],
            'marker': public_summary_marker(_validate_marker(marker_record)),
            'target': public['target'],
            'v2_hashes_unchanged': True,
        }
    except Exception:
        if stage is not None:
            try:
                shutil.rmtree(str(stage))
            except OSError:
                pass
        # Only rollback files created by this migration transaction. v3 was
        # empty before starting unless a matching interrupted marker existed.
        try:
            if marker_record:
                _remove_created_targets(v3_root, marker_record, protector)
        except Exception:
            pass
        _cleanup_staging(v3_root)
        raise
    finally:
        if lock_context is not None:
            try:
                lock_context.__exit__(None, None, None)
            except Exception:
                pass


def public_summary_marker(marker):
    return {
        'version': marker.get('version'),
        'status': marker.get('status'),
        'plan_id': marker.get('plan_id', ''),
        'created_at': marker.get('created_at', ''),
        'updated_at': marker.get('updated_at', ''),
        'summary': copy.deepcopy(marker.get('summary', {})),
    }


def migration_status(v3_root, protector):
    try:
        marker = _load_marker(v3_root, protector)
    except MigrationError as exc:
        return {'status': 'error', 'error': str(exc)}
    if marker is None:
        return {'status': 'none'}
    result = public_summary_marker(marker)
    result['files_match'] = _verify_marker_files(v3_root, marker)
    return result


def rollback_migration(v2_root, v3_root, protector, *, confirm=False):
    if confirm is not True:
        raise MigrationError('需要用户明确确认后才能回退。')
    v3_root = Path(v3_root)
    marker = _load_marker(v3_root, protector)
    if marker is None:
        raise MigrationError('未找到可回退的迁移记录。')
    if (not has_v2(v2_root) or
            {k: v['sha256'] for k, v in _hash_tree(v2_root).items()} != marker['source']):
        raise MigrationError('旧版 v2 数据丢失或已变化，不能自动回退。')
    if marker['status'] == 'applying':
        if not _verify_live_against_marker(v3_root, marker):
            raise MigrationError('中断后 v3 文件已变化，不能自动回退。')
    else:
        # Refuse if user added data after migration or files were changed.
        allowed = {MARKER_NAME, 'residential.bin', 'subscriptions.bin'}
        extra = []
        if v3_root.is_dir():
            for entry in v3_root.iterdir():
                if entry.name in allowed or entry.name.startswith(STAGING_PREFIX) or _diagnostics_only(entry):
                    continue
                if entry.is_dir() and not any(entry.iterdir()):
                    continue
                extra.append(entry.name)
        if extra:
            raise MigrationError('v3 在迁移后存在其他数据，不能自动回退：' + '、'.join(sorted(extra)))
        if not _verify_marker_files(v3_root, marker) or not _verify_live_against_marker(v3_root, marker):
            raise MigrationError('v3 迁移文件已变化，不能自动回退。')
        try:
            residential_policy.ResidentialStore(
                v3_root / 'residential.bin', protector).load()
            subscription_vault.Vault(v3_root, protector).load()
        except Exception:
            raise MigrationError('v3 迁移状态无法回读，不能自动回退。') from None
    for name in V3_TARGET_FILES + (MARKER_NAME,):
        try:
            (v3_root / name).unlink(missing_ok=True)
        except OSError:
            raise MigrationError('无法清理 v3 迁移文件。') from None
    _cleanup_staging(v3_root)
    warnings = []
    # Check whether v2 Firefox marker is still present; never rewrite profile.
    try:
        if has_v2(v2_root):
            state_bytes = _read_limited(Path(v2_root) / 'state.bin')
            if state_bytes:
                state = json.loads(protector(state_bytes, True).decode('utf-8'))
                ff = state.get('firefox') if isinstance(state, dict) else None
                if isinstance(ff, dict) and not firefox_binding.matches(ff):
                    warnings.append('旧版 Firefox 绑定标记已被后续操作改变；旧版可能要求重新应用绑定。')
    except Exception:
        warnings.append('未能核对旧版 Firefox 标记；旧版 v2 数据保持未修改。')
    return {'ok': True, 'rolled_back': True, 'v2_preserved': True,
            'warnings': warnings,
            'message': '已移除 v3 迁移生成的状态；旧版 v2 数据保持原样，可重新启动旧版。'}
