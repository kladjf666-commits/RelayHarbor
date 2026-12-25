"""Local subscription snapshots and transactional runtime preflight/activation."""
import copy
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
import re
import threading

import config_model
import routing

_REMOTE = re.compile(r'^[A-Za-z][A-Za-z0-9+.-]*://')
_INCLUDE_FLAGS = ('include-all', 'include-all-proxies', 'include-all-providers')


@dataclass(frozen=True)
class RawSnapshot:
    source: str
    data: bytes
    sha256: str

    @property
    def size(self):
        return len(self.data)


@dataclass
class Subscription:
    snapshot: RawSnapshot
    model: config_model.ConfigModel

    def preflight(self, mixed_port):
        return routing.compile_subscription(self.model, mixed_port, deny_only=True)

    def runtime(self, mixed_port):
        return routing.compile_subscription(self.model, mixed_port)


@dataclass
class PreflightResult:
    payload: dict
    groups: dict
    rules: list
    model: config_model.ConfigModel


@dataclass
class ActivationResult:
    payload: dict
    groups: dict
    rules: list
    model: config_model.ConfigModel
    preflight: object = None


def read_snapshot(source, *, max_bytes=config_model.MAX_SOURCE_BYTES):
    text = str(source)
    if _REMOTE.match(text) or text.replace('/', '\\').startswith('\\\\'):
        raise config_model.ConfigError(
            '远程订阅来源本轮不支持；未发起网络请求。', field='source', code='remote_source')
    path = Path(source)
    try:
        info = path.stat()
    except OSError as exc:
        raise config_model.ConfigError('本地订阅文件不可读取。', field='source', code='missing') from exc
    if not path.is_file():
        raise config_model.ConfigError('本地订阅来源不是文件。', field='source', code='missing')
    if info.st_size > max_bytes:
        raise config_model.ConfigError('订阅文件超过大小限制。', field='source', code='size')
    try:
        with path.open('rb') as handle:
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise config_model.ConfigError('本地订阅文件不可读取。', field='source', code='missing') from exc
    if len(data) > max_bytes:
        raise config_model.ConfigError('订阅文件超过大小限制。', field='source', code='size')
    return RawSnapshot(str(path), data, hashlib.sha256(data).hexdigest())


def load_local(source):
    snapshot = read_snapshot(source)
    parsed = config_model.parse_source(snapshot.data)
    model = config_model.normalize(parsed)
    return Subscription(snapshot, model)


def _runtime_rule_type(kind):
    kind = kind.strip().upper()
    if kind in ('MATCH', 'FINAL'):
        return 'match'
    if kind == 'SUB-RULE':
        return 'subrules'
    if kind == 'IP-CIDR6':
        return 'ipcidr'
    return kind.replace('-', '').replace('_', '').lower()


def _verify_rules(model, actual):
    if not isinstance(actual, list) or len(actual) != len(model.rules):
        raise config_model.ConfigError('规则数量与回读不一致。', field='$.rules', code='readback')
    simple_payload = {
        'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD', 'DOMAIN-REGEX', 'IP-CIDR',
        'IP-CIDR6', 'SRC-IP-CIDR', 'DST-PORT', 'SRC-PORT', 'PROCESS-PATH',
        'PROCESS-NAME', 'PROCESS-PATH-REGEX', 'PROCESS-NAME-REGEX', 'GEOIP',
        'GEOSITE', 'NETWORK',
    }
    for index, (expected, item) in enumerate(zip(model.rules, actual)):
        field = '$.rules[{}]'.format(index)
        if not isinstance(item, dict) or (item.get('extra') or {}).get('disabled'):
            raise config_model.ConfigError('规则回读格式无效。', field=field, code='readback')
        meta = config_model.rule_metadata(expected)
        if item.get('proxy') != meta['target']:
            raise config_model.ConfigError('规则目标顺序与回读不一致。', field=field, code='readback')
        if str(item.get('type', '')).lower() != _runtime_rule_type(meta['kind']):
            raise config_model.ConfigError('规则类型与回读不一致。', field=field, code='readback')
        if meta['kind'] in ('MATCH', 'FINAL'):
            if item.get('payload', '') != '':
                raise config_model.ConfigError('MATCH 规则回读异常。', field=field, code='readback')
        elif meta['kind'] in simple_payload or meta['kind'] == 'SUB-RULE':
            expected_payload = ','.join(meta['fields'][1:meta['index']]).strip()
            actual_payload = item.get('payload', '')
            if not isinstance(actual_payload, str) or actual_payload.casefold() != expected_payload.casefold():
                raise config_model.ConfigError('规则条件与回读不一致。', field=field, code='readback')


def _verify_groups(model, groups, selections=None):
    if not isinstance(groups, dict) or set(groups) - {'GLOBAL'} != set(model.groups()):
        raise config_model.ConfigError('组名与配置不一致。', field='$.proxy-groups', code='readback')
    for index, group in enumerate(model.proxy_groups):
        name = group['name']
        field = '$.proxy-groups[{}]'.format(index)
        item = groups.get(name) if isinstance(groups, dict) else None
        if not isinstance(item, dict) or not isinstance(item.get('all'), list):
            raise config_model.ConfigError('代理组回读失败。', field=field, code='readback')
        members = item['all']
        if not members or not all(isinstance(member, str) for member in members):
            raise config_model.ConfigError('组成员回读无效。', field=field, code='readback')
        filtered = any(group.get(key) for key in ('filter', 'exclude-filter', 'exclude-type'))
        expected = model.expected_group_members(group)
        if (set(members) - set(expected) or
                (not filtered and set(expected) != set(members))):
            raise config_model.ConfigError('组成员与配置不一致。', field=field, code='readback')
        explicit_only = (not group.get('use') and not filtered
                         and not any(group.get(key) for key in _INCLUDE_FLAGS))
        if explicit_only and members != list(group.get('proxies', [])):
            raise config_model.ConfigError('组成员列表与配置不一致。', field=field, code='readback')
        if group.get('type', '').lower() == 'select' and item.get('now') not in members:
            raise config_model.ConfigError('当前选择不在组成员中。', field=field, code='readback')
        if selections and name in selections and item.get('now') != selections[name]:
            raise config_model.ConfigError('当前选择与预期不一致。', field=field, code='readback')


def _verify_deny(rules):
    if (not isinstance(rules, list) or len(rules) != 1 or not isinstance(rules[0], dict)
            or str(rules[0].get('type', '')).lower() != 'match'
            or rules[0].get('proxy') != 'REJECT'
            or (rules[0].get('extra') or {}).get('disabled')):
        raise config_model.ConfigError('预检回读不是全拒绝规则。', field='$.rules', code='readback')


# These hashes pin the offline snapshots used by this build. Client settings
# and remote subscriptions cannot select a file, replacement URL or updater.
_GEO_FILES = {
    'Country.mmdb': 'c03dce77031b24ae3fe1aa1c2206cedf8cbbbd0b563002f6e83f71d72a8584aa',
    'geosite.dat': '346e6ea9fe56ad1d72d5b1b9a91cd849fdfae705c09c4c2619e283d53e7fbf4d',
}


def _stage_geo(host, model):
    # The macOS host supplies its signed bundle path. No subscription field or
    # remote URL participates in choosing the database or its expected hash.
    bundled = getattr(host, 'geo_directory', None)
    for needed, name in ((model.needs_country, 'Country.mmdb'), (model.needs_sites, 'geosite.dat')):
        if not needed:
            continue
        # Elevated Mihomo uses a private -d directory. Only the owner can
        # confirm which pinned assets it successfully staged before launch.
        launcher = getattr(host, 'tun_launcher', None)
        if launcher is not None:
            if name not in launcher.geo_files:
                raise config_model.ConfigError(
                    'TUN 内核缺少已校验的离线分流库 ' + name +
                    '，请补齐 %LOCALAPPDATA%\\RelayHarbor\\geo 后重新连接。', code='geo_missing')
            continue
        try:
            directory = getattr(host, 'directory', None)
            if not directory or not Path(directory).is_absolute():
                raise OSError()
            dest = Path(directory) / name
            if not dest.exists():
                if bundled is not None:
                    source = Path(bundled) / name
                else:
                    base = Path(os.environ.get('LOCALAPPDATA') or Path.home())
                    source = base / 'RelayHarbor' / 'geo' / name
                if source.is_symlink() or not source.is_file() or source.stat().st_size > 32 * 1024 * 1024:
                    raise OSError()
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != _GEO_FILES[name]:
                    raise OSError()
                with dest.open('xb') as output:
                    output.write(data)
            if (dest.is_symlink() or not dest.is_file() or dest.stat().st_size > 32 * 1024 * 1024 or
                    hashlib.sha256(dest.read_bytes()).hexdigest() != _GEO_FILES[name]):
                raise OSError()
        except OSError:
            if bundled is not None:
                raise config_model.ConfigError(
                    f'离线数据库 {name} 缺失、无法读取或校验失败，请检查应用包。', code='geo_missing') from None
            raise config_model.ConfigError(
                '缺少或无法校验离线分流文件 %LOCALAPPDATA%\\RelayHarbor\\geo\\' + name +
                '，已停止加载，未下载资源。', code='geo_missing') from None


class ConfigSession:
    """Only an unchanged, preflighted candidate may replace the confirmed state."""

    def __init__(self, host, api, *, baseline=None, confirmed=None):
        self.host = host
        self.api = api
        self._lock = threading.RLock()
        self.baseline = copy.deepcopy(baseline) if baseline is not None else routing.deny_payload(host.port)
        self.confirmed_payload = copy.deepcopy(confirmed)
        self.confirmed_model = None
        if confirmed is not None:
            self.confirmed_model = config_model.normalize({
                k: v for k, v in confirmed.items() if k in config_model.ROOT_FIELDS}, allow_geo=True)
        self._previous_choices = {}
        self._policy = None
        self.confirmed_policy = None
        self._clear_pending()

    def _clear_pending(self):
        self.preflight_result = None
        self._candidate = None
        self._choices = {}
        self._policy = None

    @property
    def previous_payload(self):
        return copy.deepcopy(self.confirmed_payload if self.confirmed_payload is not None
                             else self.baseline)

    def _verify_settings(self):
        settings = self.api.configs()
        if (settings.get('mode') != 'rule' or settings.get('mixed-port') != self.host.port
                or settings.get('allow-lan') is not False
                or settings.get('bind-address') != '127.0.0.1'):
            raise config_model.ConfigError('运行入口回读不一致。', field='$', code='readback')

    def _select(self, model, selections):
        groups = self.api.groups()
        _verify_groups(model, groups)
        definitions = model.groups()
        for name, node in selections.items():
            if (name not in definitions or definitions[name]['type'] != 'select'
                    or node not in groups[name]['all']):
                raise config_model.ConfigError('节点选择不可用。', field='$.proxy-groups',
                                               code='selection')
        for name, node in selections.items():
            if groups[name].get('now') != node:
                self.api.select(name, node)
        if selections:
            groups = self.api.groups()
            _verify_groups(model, groups, selections)
        return groups

    def _restore(self):
        self._clear_pending()
        try:
            self.api.load_config(self.previous_payload)
            self._verify_settings()
            if self.confirmed_model is None:
                _verify_deny(self.api.rules())
            else:
                self._select(self.confirmed_model, self._previous_choices)
                rules = self.api.rules()
                if self.confirmed_policy is not None:
                    self.confirmed_policy.verify(self.confirmed_model, rules)
                else:
                    _verify_rules(self.confirmed_model, rules)
        except Exception:
            # A successful PUT alone cannot establish that rollback worked.
            # Make a final attempt to park the core in a verified deny state.
            try:
                self.api.load_config(routing.deny_payload(self.host.port))
                self._verify_settings()
                _verify_deny(self.api.rules())
            except Exception:
                raise config_model.ConfigError(
                    '未能恢复配置，阻断状态无法确认。', field='$', code='rollback') from None
            raise config_model.ConfigError(
                '未能恢复配置，已回读全拒绝规则。', field='$', code='rollback') from None

    def preflight(self, model, *, selections=None, policy=None, delay_only=False):
        with self._lock:
            if self._candidate is not None:
                raise config_model.ConfigError('已有待提交的预检。', field='$', code='pending')
            # Do not trust callers to leave the normalized model immutable.
            candidate = config_model.normalize(model.to_dict(), allow_geo=True)
            _stage_geo(self.host, candidate)
            choices = dict(selections or {})
            payload = routing.compile_subscription(candidate, self.host.port, deny_only=True)
            if delay_only:
                # Only an explicit delay test needs to resolve the real proxy
                # endpoints. The normalized DNS schema excludes listen ports.
                if candidate.hosts:
                    payload['hosts'] = candidate.hosts
                if candidate.dns:
                    payload['dns'] = candidate.dns
                payload.update({'tcp-concurrent': True, 'unified-delay': True, 'ipv6': True})
            if self.confirmed_model is not None:
                live = self.api.groups()
                _verify_groups(self.confirmed_model, live)
                self._previous_choices = {
                    g['name']: live[g['name']]['now']
                    for g in self.confirmed_model.proxy_groups if g['type'] == 'select'}
            try:
                self.api.load_config(payload)
                self._verify_settings()
                rules = self.api.rules()
                _verify_deny(rules)
                groups = self._select(candidate, choices)
            except Exception:
                self._restore()
                raise
            self._candidate = candidate
            self._choices = choices
            self._policy = policy
            self.preflight_result = PreflightResult(payload, groups, rules, model)
            return self.preflight_result

    def commit(self, model, preflight=None, *, selections=None, verify=None):
        with self._lock:
            candidate = self._candidate
            if candidate is None or (preflight is not None and preflight is not self.preflight_result):
                raise config_model.ConfigError('缺少当前预检结果。', field='$', code='pending')
            try:
                if model.to_dict() != candidate.to_dict():
                    raise config_model.ConfigError('配置在预检后发生变化。', field='$', code='stale')
                choices = self._choices if selections is None else dict(selections)
                _verify_deny(self.api.rules())
                self._select(candidate, choices)
                policy = self._policy
                if policy is not None:
                    payload = policy.compile(candidate)
                else:
                    payload = routing.compile_subscription(candidate, self.host.port)
                _stage_geo(self.host, candidate)
                if hasattr(policy, 'before_load'):
                    policy.before_load(self.host)
                self.api.load_config(payload)
                self._verify_settings()
                groups = self._select(candidate, choices)
                rules = self.api.rules()
                if policy is not None:
                    policy.verify(candidate, rules)
                else:
                    _verify_rules(candidate, rules)
                result = ActivationResult(payload, groups, rules, model, self.preflight_result)
                # The caller's final port, TUN and group checks are part of
                # this transaction. Retain the old rollback target until then.
                if verify is not None:
                    verify(result)
            except Exception:
                self._restore()
                raise
            self.confirmed_payload = copy.deepcopy(payload)
            self.confirmed_model = candidate
            confirmed_policy = policy
            self._clear_pending()
            self.confirmed_policy = confirmed_policy
            return result

    def apply(self, model, *, selections=None, verify=None, policy=None):
        with self._lock:
            result = self.preflight(model, selections=selections, policy=policy)
            return self.commit(model, result, verify=verify)

    def discard(self):
        with self._lock:
            if self._candidate is not None:
                self._restore()
