"""DPAPI-protected subscription registry, snapshots and provider cache.

Only this module knows the storage layout. All metadata, source URLs, raw
subscription snapshots and provider cache bytes are encrypted through the
caller-provided current-user protector before touching disk. Blob paths are
generated names inside fixed subdirectories; subscription input paths are
never used as filesystem paths.
"""
import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import uuid

import config_model
import subscription_fetch

VAULT_VERSION = 1
MAX_SUBSCRIPTIONS = 100
MAX_NAME_LENGTH = 80
SNAPSHOT_DIR = 'snapshots'
PROVIDER_DIR = 'providers'
_ID_RE = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
_BLOB_RE = re.compile(r'^[A-Za-z0-9._-]{1,120}$')


class VaultError(Exception):
    """Sanitized storage error."""


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def new_id():
    return uuid.uuid4().hex[:16]


def clean_name(value, fallback='订阅'):
    if isinstance(value, str):
        text = ''.join(char for char in value
                       if char >= ' ' and char != '\x7f').strip()
        if text:
            return text[:MAX_NAME_LENGTH]
    return fallback


def local_identity(source):
    try:
        resolved = str(Path(source).resolve(strict=False))
    except OSError:
        resolved = os.path.abspath(str(source))
    return os.path.normcase(os.path.normpath(resolved))


def source_identity(kind, source):
    if kind == 'local':
        canonical = local_identity(source)
    else:
        canonical = str(source).strip()
    return sha256_hex((kind + '\0' + canonical).encode('utf-8'))


def default_display(kind, source):
    if kind == 'local':
        try:
            return Path(source).name
        except Exception:
            return '本地配置'
    return subscription_fetch.safe_display_url(source)


def _atomic_protected_write(path, data, protector):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    protected = protector(data, False)
    temporary = None
    try:
        with NamedTemporaryFile(dir=str(path.parent), delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(protected)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temporary), str(path))
        temporary = None
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


def _safe_blob_rel(rel, expected_dir=None):
    if not isinstance(rel, str):
        raise VaultError('本地缓存路径无效。')
    path = Path(rel)
    if path.is_absolute() or len(path.parts) != 2:
        raise VaultError('本地缓存路径无效。')
    folder, name = path.parts
    if folder not in (SNAPSHOT_DIR, PROVIDER_DIR):
        raise VaultError('本地缓存路径无效。')
    if expected_dir is not None and folder != expected_dir:
        raise VaultError('本地缓存路径无效。')
    if not _BLOB_RE.fullmatch(name) or '..' in name:
        raise VaultError('本地缓存路径无效。')
    return path


def _empty_usage():
    return subscription_fetch.unknown_usage()


def _clean_usage(value):
    if not isinstance(value, dict):
        return _empty_usage()
    known = bool(value.get('known'))
    result = _empty_usage()
    for key in ('upload', 'download', 'used', 'total', 'remaining', 'expire'):
        number = value.get(key, 0)
        if isinstance(number, int) and not isinstance(number, bool) and 0 <= number:
            result[key] = number
    result['known'] = known
    result['remainingKnown'] = known and bool(value.get('remainingKnown'))
    if not result['remainingKnown']:
        result['remaining'] = 0
    text = value.get('expireText', '')
    result['expireText'] = text if isinstance(text, str) else ''
    return result


class Vault:
    def __init__(self, data_root, protector):
        self.root = Path(data_root)
        self.path = self.root / 'subscriptions.bin'
        self.protector = protector

    def empty(self):
        return {
            'version': VAULT_VERSION, 'active_id': None, 'normal_mode': 'rule',
            'subscriptions': [],
        }

    def _clean_entry(self, raw):
        if not isinstance(raw, dict):
            raise VaultError('本地订阅存储格式无效。')
        ident = raw.get('id')
        if not isinstance(ident, str) or not _ID_RE.fullmatch(ident):
            raise VaultError('本地订阅存储标识无效。')
        kind = raw.get('kind')
        if kind not in ('local', 'https'):
            raise VaultError('本地订阅存储类型无效。')
        source = raw.get('source')
        if not isinstance(source, str) or not source:
            raise VaultError('本地订阅存储来源无效。')
        name = clean_name(raw.get('name'), default_display(kind, source))
        snapshot_file = _safe_blob_rel(raw.get('snapshot_file'), SNAPSHOT_DIR)
        snapshot_sha = raw.get('snapshot_sha256')
        if not isinstance(snapshot_sha, str) or not re.fullmatch(r'[0-9a-f]{64}', snapshot_sha):
            raise VaultError('本地订阅快照摘要无效。')
        entry = {
            'id': ident, 'name': name, 'kind': kind, 'source': source,
            # Older clients used the display origin when no name was supplied.
            'auto_name': kind == 'https' and raw.get(
                'auto_name', name == default_display(kind, source)) is True,
            'display': default_display(kind, source),
            'source_hash': source_identity(kind, source),
            'snapshot_file': str(snapshot_file).replace('\\', '/'),
            'snapshot_sha256': snapshot_sha,
            'snapshot_size': int(raw.get('snapshot_size', 0)),
            'updated_at': raw.get('updated_at') if isinstance(raw.get('updated_at'), str) else '',
            'last_attempt_at': raw.get('last_attempt_at') if isinstance(raw.get('last_attempt_at'), str) else '',
            'refresh_status': raw.get('refresh_status') if raw.get('refresh_status') in ('ok', 'error', 'never') else 'never',
            'refresh_error': raw.get('refresh_error') if isinstance(raw.get('refresh_error'), str) else '',
            'usage': _clean_usage(raw.get('usage')),
            'etag': raw.get('etag') if isinstance(raw.get('etag'), str) else '',
            'last_modified': raw.get('last_modified') if isinstance(raw.get('last_modified'), str) else '',
            'providers': {},
        }
        providers = raw.get('providers')
        if isinstance(providers, dict):
            for provider_name, item in providers.items():
                if not isinstance(provider_name, str) or not isinstance(item, dict):
                    continue
                rel = _safe_blob_rel(item.get('file'), PROVIDER_DIR)
                digest = item.get('sha256')
                url_hash = item.get('urlHash')
                if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
                    continue
                if not isinstance(url_hash, str) or not re.fullmatch(r'[0-9a-f]{64}', url_hash):
                    continue
                entry['providers'][provider_name] = {
                    'urlHash': url_hash,
                    'file': str(rel).replace('\\', '/'),
                    'sha256': digest,
                    'fetchedAt': item.get('fetchedAt') if isinstance(item.get('fetchedAt'), str) else '',
                }
        previous = raw.get('previous')
        if previous is not None:
            if (not isinstance(previous, dict) or 'previous' in previous
                    or previous.get('id') != ident or previous.get('source') != source):
                raise VaultError('订阅回退记录无效。')
            entry['previous'] = self._clean_entry(previous)
        return entry

    def load(self):
        if not self.path.is_file():
            return self.empty()
        try:
            encrypted = self.path.read_bytes()
            data = json.loads(self.protector(encrypted, True).decode('utf-8'))
            if not isinstance(data, dict) or data.get('version') != VAULT_VERSION:
                raise ValueError()
            active = data.get('active_id')
            if active is not None and (not isinstance(active, str) or not _ID_RE.fullmatch(active)):
                raise ValueError()
            mode = data.get('normal_mode', 'rule')
            if mode not in ('rule', 'global', 'direct'):
                mode = 'rule'
            raw_subs = data.get('subscriptions')
            if not isinstance(raw_subs, list) or len(raw_subs) > MAX_SUBSCRIPTIONS:
                raise ValueError()
            subs = [self._clean_entry(item) for item in raw_subs]
            ids = [item['id'] for item in subs]
            if len(set(ids)) != len(ids):
                raise ValueError()
            if active is not None and active not in ids:
                active = None
            return {'version': VAULT_VERSION, 'active_id': active,
                    'normal_mode': mode, 'subscriptions': subs}
        except VaultError:
            raise
        except Exception:
            raise VaultError('本地订阅存储损坏或属于其他账户，未覆盖原文件。') from None

    def save(self, data):
        raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode('utf-8')
        _atomic_protected_write(self.path, raw, self.protector)

    def blob_path(self, rel, expected_dir=None):
        safe = _safe_blob_rel(rel, expected_dir)
        return self.root / safe

    def read_blob(self, rel, expected_dir=None):
        path = self.blob_path(rel, expected_dir)
        try:
            return self.protector(path.read_bytes(), True)
        except FileNotFoundError:
            raise VaultError('本地订阅快照或缓存缺失。') from None
        except Exception:
            raise VaultError('本地订阅快照或缓存无法解密。') from None

    def write_blob(self, rel, data, expected_dir=None):
        path = self.blob_path(rel, expected_dir)
        _atomic_protected_write(path, bytes(data), self.protector)

    def delete_blob(self, rel, expected_dir=None):
        try:
            path = self.blob_path(rel, expected_dir)
            path.unlink()
        except FileNotFoundError:
            pass
        except (OSError, VaultError):
            pass


# ----------------------------------------------------------- provider helpers
def _provider_names(parsed):
    if not isinstance(parsed, dict):
        return {}
    raw = parsed.get('proxy-providers')
    return raw if isinstance(raw, dict) else {}


def provider_specs(parsed):
    """Return {name: {'remote': bool, 'url': str|None, 'invalid': bool}}."""
    specs = {}
    for name, definition in _provider_names(parsed).items():
        if not isinstance(name, str) or not isinstance(definition, dict):
            continue
        kind = definition.get('type')
        if kind == 'inline':
            specs[name] = {'remote': False, 'url': None, 'invalid': False}
            continue
        if kind not in ('http', 'https'):
            specs[name] = {'remote': False, 'url': None, 'invalid': True}
            continue
        url = definition.get('url')
        if not isinstance(url, str) or not url:
            specs[name] = {'remote': True, 'url': None, 'invalid': True}
        else:
            specs[name] = {'remote': True, 'url': url, 'invalid': False}
    return specs


def provider_url_hash(url):
    return sha256_hex(str(url).encode('utf-8'))


def provider_blob_name(sub_id, provider_name, content_sha):
    key = sha256_hex(provider_name.encode('utf-8'))[:16]
    return '{}-{}-{}-{}.bin'.format(sub_id, key, content_sha[:16], new_id())


def extract_provider_proxies(data, field='$.proxy-providers'):
    """Parse one fetched provider resource into a proxies list."""
    parsed = config_model.parse_source(data)
    if isinstance(parsed, list):
        proxies = parsed
    elif isinstance(parsed, dict):
        if set(parsed) - {'proxies'}:
            raise config_model.ConfigError('提供器包含不支持的字段。', field=field, code='provider')
        proxies = parsed.get('proxies')
    else:
        proxies = None
    if not isinstance(proxies, list):
        raise config_model.ConfigError('提供器缺少代理列表。', field=field, code='provider')
    # Validate the proxy payload independently so bad provider data is
    # rejected before it is cached or can be activated.
    config_model.normalize({
        'proxy-providers': {'ProviderCheck': {'type': 'inline', 'payload': proxies}},
        'rules': ['MATCH,DIRECT'],
    })
    return copy.deepcopy(proxies)


def provider_requests(parsed):
    """Explicit user refresh: identify remote proxy-providers to fetch."""
    requests = []
    for name, spec in provider_specs(parsed).items():
        if spec['invalid']:
            raise config_model.ProviderCacheMissing(
                '提供器定义缺少有效的 HTTPS 地址。',
                field='$.proxy-providers.' + name)
        if spec['remote']:
            requests.append((name, spec['url']))
    return requests


def _embed_provider(parsed, name, payload):
    current = parsed.get('proxy-providers')
    updated = copy.deepcopy(current) if isinstance(current, dict) else {}
    updated[name] = {'type': 'inline', 'payload': copy.deepcopy(payload)}
    parsed['proxy-providers'] = updated


def prepare_parsed_with_payloads(parsed, payloads):
    """Prepare parsed subscription tree using explicit provider payloads."""
    if not isinstance(parsed, dict):
        return parsed
    for name, spec in provider_specs(parsed).items():
        if not spec['remote']:
            continue
        if spec['invalid']:
            raise config_model.ProviderCacheMissing(
                '提供器定义缺少有效的 HTTPS 地址。', field='$.proxy-providers.' + name)
        if name not in payloads:
            raise config_model.ProviderCacheMissing(
                '提供器缺少受管本地缓存；本轮不联网获取。',
                field='$.proxy-providers.' + name)
        _embed_provider(parsed, name, payloads[name])
    return parsed


def prepare_parsed_from_cache(raw_bytes, entry, vault):
    """Prepare and validate a stored snapshot using only its encrypted cache."""
    parsed = config_model.parse_source(raw_bytes)
    if isinstance(parsed, dict):
        cached = entry.get('providers') if isinstance(entry.get('providers'), dict) else {}
        for name, spec in provider_specs(parsed).items():
            if not spec['remote']:
                continue
            if spec['invalid']:
                raise config_model.ProviderCacheMissing(
                    '提供器定义缺少有效的 HTTPS 地址。', field='$.proxy-providers.' + name)
            item = cached.get(name)
            if not isinstance(item, dict) or item.get('urlHash') != provider_url_hash(spec['url']):
                raise config_model.ProviderCacheMissing(
                    '提供器缺少受管本地缓存；本轮不联网获取。',
                    field='$.proxy-providers.' + name)
            try:
                data = vault.read_blob(item['file'], PROVIDER_DIR)
            except VaultError:
                raise config_model.ProviderCacheMissing(
                    '提供器受管缓存不可读取。', field='$.proxy-providers.' + name) from None
            if sha256_hex(data) != item.get('sha256'):
                raise config_model.ProviderCacheMissing(
                    '提供器受管缓存校验失败。', field='$.proxy-providers.' + name)
            try:
                payload = extract_provider_proxies(
                    data, field='$.proxy-providers.' + name + '.payload')
            except config_model.ConfigError:
                raise config_model.ProviderCacheMissing(
                    '提供器受管缓存内容无效。', field='$.proxy-providers.' + name) from None
            _embed_provider(parsed, name, payload)
    return parsed


def normalize_snapshot(raw_bytes, entry=None, vault=None):
    if entry is not None and vault is not None:
        prepared = prepare_parsed_from_cache(raw_bytes, entry, vault)
    else:
        prepared = config_model.parse_source(raw_bytes)
    return config_model.normalize_subscription(prepared)


def usage_summary(usage):
    usage = _clean_usage(usage)
    if not usage.get('known'):
        text = '服务商额度未知'
        if usage.get('expireText'):
            text += ' · 到期 ' + usage['expireText']
        return text
    parts = ['已用 {}'.format(usage['used'])]
    parts.append('总量 {}'.format(usage['total']) if usage['total'] > 0 else '总量未知')
    if usage['remainingKnown']:
        parts.append('剩余 {}'.format(usage['remaining']))
    else:
        parts.append('剩余未知')
    parts.append('到期 ' + (usage['expireText'] or '未知'))
    return ' · '.join(parts)


def remove_snapshot_files(vault, entry):
    vault.delete_blob(entry.get('snapshot_file'), SNAPSHOT_DIR)
    providers = entry.get('providers')
    if isinstance(providers, dict):
        for item in providers.values():
            if isinstance(item, dict):
                vault.delete_blob(item.get('file'), PROVIDER_DIR)
    # Remove obsolete snapshots/providers for this subscription id that are no
    # longer referenced by the registry entry (best effort, encrypted blobs).
    keep = {entry.get('snapshot_file')}
    if isinstance(providers, dict):
        for item in providers.values():
            if isinstance(item, dict):
                keep.add(item.get('file'))
    try:
        for folder in (SNAPSHOT_DIR, PROVIDER_DIR):
            directory = vault.root / folder
            if not directory.is_dir():
                continue
            for path in directory.iterdir():
                rel = folder + '/' + path.name
                if path.name.startswith(entry['id'] + '-') and rel not in keep:
                    try:
                        path.unlink()
                    except OSError:
                        pass
    except OSError:
        pass
