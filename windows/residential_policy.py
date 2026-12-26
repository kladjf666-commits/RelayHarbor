"""T09 residential chain, application policies and DPAPI-encrypted configuration.

The residential profile/password and application policies are stored only in
the current-account-protected residential.bin file. Runtime payloads are built
from the read-only subscription model on every transaction; generated
residential exits are added only to the payload, never to subscription groups.
"""
import copy
import errno
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
from tempfile import NamedTemporaryFile
import threading
from types import SimpleNamespace

import config_model
import routing
import subscription_policy
import xray_home


RESIDENTIAL_PREFIX = '__rh_home_'
ORIGINAL_SUBREPORT = '__rh_home_original'
FRONT_EXIT_NAME = '__rh_home_front'
CONFIG_VERSION = 1
APP_POLICIES = ('original', 'residential')
DEFAULT_APP_POLICY = 'default'
FIREFOX_ADAPTER = 'firefox'
FIREFOX_LISTENER_PREFIX = 'RelayHarbor-'
_LOCAL_NETWORKS = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16')
_BYPASS_TARGETS = frozenset({
    'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'PASS-RULE', 'COMPATIBLE',
})


class StoreError(Exception):
    pass


def _error(message, field='$', code='config'):
    raise config_model.ConfigError(message, field=field, code=code)


def empty_config():
    return {'version': CONFIG_VERSION, 'profile': None, 'enabled': False,
            'mode': 'rule', 'apps': [], 'firefox': None}


def _clean_text(value, limit, field, *, allow_empty=True):
    if not isinstance(value, str):
        _error('必须是字符串', field=field, code='type')
    if len(value) > limit:
        _error('内容超过长度限制', field=field, code='limit')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        _error('包含不允许的字符', field=field, code='value')
    if not allow_empty and not value:
        _error('不能为空', field=field, code='value')
    return value


def _valid_server(server):
    if not isinstance(server, str) or not server or len(server) > 253:
        return False
    if server != server.strip() or re.search(r'[\s/\\@?#]', server):
        return False
    try:
        ipaddress.ip_address(server)
        return True
    except ValueError:
        pass
    if ':' in server:
        return False
    return all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', part)
               for part in server.rstrip('.').split('.'))


def normalize_profile(data, existing=None):
    if not isinstance(data, dict):
        _error('住宅代理配置格式无效', field='$.residential.profile', code='type')
    kind = data.get('type')
    if kind not in ('http', 'https', 'socks5'):
        _error('请选择 HTTP、HTTPS 或 SOCKS5 住宅代理', field='$.residential.type', code='type')
    server = data.get('server')
    if not isinstance(server, str) or not _valid_server(server.strip()):
        _error('住宅代理服务器应为域名或 IP，不含协议和路径', field='$.residential.server', code='value')
    server = server.strip()
    port = data.get('port')
    if isinstance(port, str) and re.fullmatch(r'[0-9]{1,5}', port.strip()):
        port = int(port.strip())
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        _error('住宅代理端口应为 1 到 65535 之间的整数', field='$.residential.port', code='port')
    username = data.get('username', '')
    password = data.get('password', '')
    if username is None:
        username = ''
    if password is None:
        password = ''
    username = _clean_text(username, 512, '$.residential.username')
    password = _clean_text(password, 2048, '$.residential.password')
    same_identity = bool(
        isinstance(existing, dict)
        and existing.get('type') == kind
        and existing.get('server') == server
        and int(existing.get('port') or 0) == port
        and (existing.get('username') or '') == username)
    if not password and username:
        if same_identity and existing.get('password'):
            password = existing['password']
        else:
            _error('住宅账号或入口已变化，请输入新的住宅密码（不复用旧密码）。',
                   field='$.residential.password', code='auth')
    if password and not username:
        _error('填写密码时需同时填写用户名', field='$.residential.username', code='auth')
    engine = data.get('engine', 'mihomo')
    if engine not in ('mihomo', 'xray') or (engine == 'xray' and kind != 'http'):
        _error('Xray 住宅目前仅支持 HTTP。', field='$.residential.engine', code='engine')
    return {'type': kind, 'server': server, 'port': port,
            'username': username, 'password': password,
            **({'engine': engine} if engine == 'xray' else {})}


def profile_public(profile):
    if not isinstance(profile, dict):
        return None
    return {
        'type': profile.get('type', ''),
        'engine': profile.get('engine', 'mihomo'),
        'server': profile.get('server', ''),
        'port': int(profile.get('port') or 0),
        'username': profile.get('username', ''),
        'hasPassword': bool(profile.get('password')),
    }


def profile_validate_loaded(profile):
    if profile is None:
        return None
    if not isinstance(profile, dict):
        raise StoreError('住宅配置损坏。')
    if profile.get('type') not in ('http', 'https', 'socks5'):
        raise StoreError('住宅配置损坏。')
    server = profile.get('server')
    if not isinstance(server, str) or not _valid_server(server):
        raise StoreError('住宅配置损坏。')
    port = profile.get('port')
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise StoreError('住宅配置损坏。')
    username = profile.get('username', '')
    password = profile.get('password', '')
    if not isinstance(username, str) or not isinstance(password, str):
        raise StoreError('住宅配置损坏。')
    if len(username) > 512 or len(password) > 2048:
        raise StoreError('住宅配置损坏。')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in username + password):
        raise StoreError('住宅配置损坏。')
    if bool(username) != bool(password):
        raise StoreError('住宅配置损坏。')
    engine = profile.get('engine', 'mihomo')
    if engine not in ('mihomo', 'xray') or (engine == 'xray' and profile['type'] != 'http'):
        raise StoreError('住宅内核配置损坏。')
    return {'type': profile['type'], 'server': server, 'port': port,
            'username': username, 'password': password,
            **({'engine': engine} if engine == 'xray' else {})}


def profile_name(value):
    return _clean_text(value, 64, '$.residential.name').strip()


def profile_entries(config):
    """Only the selected profile occupies the legacy slot used by policy builders."""
    entries = []
    if config.get('profile') is not None:
        entries.append(dict(id=config.get('profileId', 'legacy'),
                            name=config.get('profileName', ''), profile=config['profile']))
    others = config.get('alternates', [])
    if not isinstance(others, list) or (not entries and others):
        raise StoreError('住宅代理列表损坏。')
    seen = set()
    result = []
    for item in entries + others:
        if not isinstance(item, dict):
            raise StoreError('住宅代理记录损坏。')
        key = item.get('id')
        if (not isinstance(key, str) or not re.fullmatch('legacy|[0-9a-f]{32}', key)
                or key in seen or item.get('profile') is None):
            raise StoreError('住宅代理标识或配置损坏。')
        seen.add(key)
        try:
            name = profile_name(item.get('name', ''))
        except config_model.ConfigError:
            raise StoreError('住宅代理名称损坏。') from None
        result.append(dict(id=key, name=name, profile=profile_validate_loaded(item['profile'])))
    return result


def set_profiles(config, entries):
    for key in ('profileId', 'profileName', 'alternates'):
        config.pop(key, None)
    config['profile'] = None
    if entries:
        first = entries[0]
        # A migrated single profile must round-trip exactly for journal verification.
        if len(entries) == 1 and first['id'] == 'legacy' and not first['name']:
            config['profile'] = first['profile']
            return
        config.update(profile=first['profile'], profileId=first['id'],
                      profileName=first['name'], alternates=entries[1:])


def normalize_app_path(path):
    if not isinstance(path, str):
        _error('应用路径必须是完整 EXE 路径', field='$.apps.path', code='path')
    text = path.strip().strip('"')
    try:
        normalized = routing.normalize(text)
    except ValueError:
        _error('请选择本机完整 EXE 路径', field='$.apps.path', code='path')
    return normalized


def is_firefox_path(path):
    return normalize_app_path(path).rsplit('\\', 1)[-1].casefold() == 'firefox.exe'


def validate_app_path(path, path_validator, *, require_existing=True):
    normalized = normalize_app_path(path)
    if require_existing and not path_validator(normalized):
        _error('应用路径不存在或已失效，请移除或重新选择后再应用。',
               field='$.apps.path', code='app_path')
    return normalized


def normalize_apps(apps, path_validator, *, require_existing=True):
    if not isinstance(apps, list):
        _error('应用策略列表格式无效', field='$.apps', code='type')
    if len(apps) > 500:
        _error('应用策略数量超过限制', field='$.apps', code='limit')
    result = []
    seen = set()
    for index, app in enumerate(apps):
        field = '$.apps[{}]'.format(index)
        if not isinstance(app, dict):
            _error('应用策略格式无效', field=field, code='type')
        policy = app.get('policy')
        if policy not in APP_POLICIES:
            _error('应用策略只能是原订阅或仅住宅 IP', field=field + '.policy', code='policy')
        normalized = validate_app_path(app.get('path'), path_validator,
                                       require_existing=require_existing)
        key = normalized.casefold()
        if key in seen:
            _error('同一应用路径不能重复添加策略', field=field + '.path', code='duplicate')
        seen.add(key)
        adapter = app.get('adapter')
        entry = {'path': normalized, 'policy': policy}
        if adapter in (None, '', 'process'):
            if is_firefox_path(normalized) and policy == 'residential':
                _error('Firefox 仅住宅 IP 需要先绑定个人配置目录。',
                       field=field + '.adapter', code='firefox')
        elif adapter == FIREFOX_ADAPTER:
            if policy != 'residential' or not is_firefox_path(normalized):
                _error('Firefox 专用绑定只适用于 Firefox 的仅住宅 IP 策略。',
                       field=field + '.adapter', code='firefox')
            entry['adapter'] = FIREFOX_ADAPTER
        else:
            _error('应用适配器类型无效', field=field + '.adapter', code='type')
        result.append(entry)
    return result


def _clean_loaded_apps(raw):
    if not isinstance(raw, list):
        raise StoreError('住宅/应用配置损坏。')
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise StoreError('住宅/应用配置损坏。')
        policy = item.get('policy')
        if policy not in APP_POLICIES:
            raise StoreError('住宅/应用配置损坏。')
        try:
            path = normalize_app_path(item.get('path'))
        except config_model.ConfigError:
            raise StoreError('住宅/应用配置损坏。') from None
        key = path.casefold()
        if key in seen:
            raise StoreError('住宅/应用配置损坏。')
        seen.add(key)
        adapter = item.get('adapter')
        entry = {'path': path, 'policy': policy}
        if adapter == FIREFOX_ADAPTER:
            if policy != 'residential' or not is_firefox_path(path):
                raise StoreError('住宅/应用配置损坏。')
            entry['adapter'] = FIREFOX_ADAPTER
        elif adapter not in (None, '', 'process'):
            raise StoreError('住宅/应用配置损坏。')
        elif is_firefox_path(path) and policy == 'residential':
            raise StoreError('住宅/应用配置损坏。')
        result.append(entry)
    return result


def _check_firefox_record(record, apps):
    if record is None:
        if any(app.get('adapter') == FIREFOX_ADAPTER for app in apps):
            raise StoreError('Firefox 绑定记录缺失。')
        return None
    if not isinstance(record, dict):
        raise StoreError('Firefox 绑定记录损坏。')
    directory = record.get('directory')
    try:
        from pathlib import Path
        if (not isinstance(directory, str) or not directory or len(directory) > 4096
                or not Path(directory).is_absolute() or directory.startswith('\\\\')):
            raise ValueError()
    except Exception:
        raise StoreError('Firefox 绑定记录损坏。') from None
    port = record.get('port')
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise StoreError('Firefox 绑定记录损坏。')
    identity_value = record.get('identity')
    if (not isinstance(identity_value, list) or len(identity_value) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in identity_value)):
        raise StoreError('Firefox 绑定记录损坏。')
    original = record.get('original')
    if not isinstance(original, dict) or len(original) > 200:
        raise StoreError('Firefox 绑定记录损坏。')
    for key, line in original.items():
        if (not isinstance(key, str) or not key or len(key) > 256
                or not isinstance(line, str) or len(line) > 8192):
            raise StoreError('Firefox 绑定记录损坏。')
    if not isinstance(record.get('created'), bool) or not isinstance(record.get('separator'), bool):
        raise StoreError('Firefox 绑定记录损坏。')
    try:
        path = normalize_app_path(record.get('path'))
    except config_model.ConfigError:
        raise StoreError('Firefox 绑定记录损坏。') from None
    if not is_firefox_path(path):
        raise StoreError('Firefox 绑定记录损坏。')
    if sum(1 for app in apps if app.get('adapter') == FIREFOX_ADAPTER) != 1:
        raise StoreError('Firefox 绑定记录与策略不一致。')
    app = next(app for app in apps if app.get('adapter') == FIREFOX_ADAPTER)
    if app['path'].casefold() != path.casefold():
        raise StoreError('Firefox 绑定记录与策略不一致。')
    return {'directory': directory, 'port': port,
            'identity': [identity_value[0], identity_value[1]],
            'original': {k: original[k] for k in sorted(original)},
            'created': record['created'], 'separator': record['separator'],
            'path': path}


class ResidentialStore:
    def __init__(self, path, protector):
        self.path = Path(path)
        self.protector = protector

    def load(self):
        if not self.path.is_file():
            return empty_config()
        try:
            raw = self.protector(self.path.read_bytes(), True)
            value = json.loads(raw.decode('utf-8'))
            if not isinstance(value, dict) or value.get('version') != CONFIG_VERSION:
                raise StoreError('住宅/应用配置损坏。')
            enabled = value.get('enabled', False)
            mode = value.get('mode', 'rule')
            if not isinstance(enabled, bool) or mode not in ('rule', 'global'):
                raise StoreError('住宅/应用配置损坏。')
            entries = profile_entries(value)
            apps = _clean_loaded_apps(value.get('apps', []))
            firefox = _check_firefox_record(value.get('firefox'), apps)
            config = {'version': CONFIG_VERSION, 'enabled': enabled, 'mode': mode,
                      'apps': apps, 'firefox': firefox}
            set_profiles(config, entries)
            return config
        except StoreError:
            raise
        except Exception:
            raise StoreError('住宅/应用配置损坏或属于其他账户，未覆盖原文件。') from None

    def save(self, config):
        try:
            firefox = _check_firefox_record(
                copy.deepcopy(config.get('firefox')),
                copy.deepcopy(config.get('apps', [])))
        except StoreError:
            raise
        record = {
            'version': CONFIG_VERSION,
            'enabled': bool(config.get('enabled')),
            'mode': config.get('mode', 'rule'),
            'apps': copy.deepcopy(config.get('apps', [])),
            'firefox': firefox,
        }
        set_profiles(record, profile_entries(config))
        raw = json.dumps(record, ensure_ascii=False, sort_keys=True).encode('utf-8')
        try:
            protected = self.protector(raw, False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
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
        except Exception:
            raise StoreError('无法保存加密住宅/应用配置。') from None


def _replace_rule_target(rule, target):
    meta = config_model.rule_metadata(rule)
    fields = list(meta['fields'])
    fields[meta['index']] = target
    return ','.join(fields)


def _rule_targets_original(rule):
    meta = config_model.rule_metadata(rule)
    if meta['kind'] == 'SUB-RULE':
        return None
    return meta['target'].strip()


def _clone_original_branch(model):
    names = {}
    for index, name in enumerate(model.sub_rules):
        names[name] = '__rh_home_orig_{}'.format(index)

    def rename(rule):
        meta = config_model.rule_metadata(rule)
        if meta['kind'] != 'SUB-RULE':
            return rule
        target = meta['target'].strip()
        if target not in names:
            _error('子规则引用无效', field='$.sub-rules', code='rule')
        return _replace_rule_target(rule, names[target])

    originals = {}
    for name, rules in model.sub_rules.items():
        originals[names[name]] = [rename(rule) for rule in rules]
    originals[ORIGINAL_SUBREPORT] = [rename(rule) for rule in model.rules]
    return originals


def _free_loopback_port(excluded=()):
    excluded = {int(p) for p in excluded if isinstance(p, int) and p > 0}
    exclusive = getattr(socket, 'SO_EXCLUSIVEADDRUSE', None)
    for attempt in range(64):
        candidate = 0 if attempt == 0 else 49152 + secrets.randbelow(16384)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                if exclusive is not None:
                    sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
                sock.bind(('127.0.0.1', candidate))
                port = sock.getsockname()[1]
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EADDRINUSE, 10013, 10048):
                continue
            raise
        if port not in excluded and port != 18758:
            return port
    _error('无法分配本机专用入口端口。', field='$.residential', code='port')


def _group_safe(model, name, seen=None):
    if seen is None:
        seen = set()
    if not isinstance(name, str) or not name:
        return False
    if name in config_model.BUILTIN_TARGETS:
        return False
    if name.startswith(RESIDENTIAL_PREFIX):
        return False
    groups = model.groups()
    if name in groups:
        if name in seen:
            return False
        seen = set(seen)
        seen.add(name)
        group = groups[name]
        members = model.expected_group_members(group)
        if not members:
            return False
        if any(group.get(key) for key in ('filter', 'exclude-filter', 'exclude-type')):
            # Filters can remove proxies dynamically; only explicit proxy sets
            # and provider members are accepted for chain dialers.
            _error('默认分流策略组使用动态过滤，无法核验所选节点',
                   field='$.proxy-groups', code='front')
        return all(_group_safe(model, member, seen) for member in members)
    return name in set(model.proxy_names())


class PolicyBuilder:
    """Compile one subscription model with the current app/residential policy."""

    def __init__(self, model, *, port, own_ports=(), normal_mode='rule',
                 normal_front='', residential_enabled=False, residential_mode='rule',
                 residential_front='', follow_selection=False, profile=None, apps=(), path_validator=None,
                 local_networks=_LOCAL_NETWORKS, listener_factory=None):
        self.model = model
        self.port = port
        self.own_ports = tuple(int(p) for p in own_ports if isinstance(p, int) and p > 0)
        self.normal_mode = normal_mode
        self.normal_front = normal_front if isinstance(normal_front, str) else ''
        self.residential_enabled = bool(residential_enabled)
        self.residential_mode = residential_mode
        self.follow_selection = follow_selection
        self.residential_front = (residential_front
                                  if isinstance(residential_front, str) else '')
        self.profile = copy.deepcopy(profile)
        self.apps = list(apps or [])
        self.path_validator = path_validator or (lambda path: Path(path).is_file())
        self.local_networks = tuple(local_networks)
        self.listener_factory = listener_factory
        self.xray = None
        self.isolated_check = False
        self.check_listener = None
        self.payload = None
        self.firefox_listener = None
        self.firefox_bound = False
        self.chain_group_targets = set()
        self._chain_nodes = []
        self._chain_names = {}

    def _validate(self, model):
        if self.normal_mode not in ('rule', 'global', 'direct'):
            _error('普通代理模式无效', field='$', code='mode')
        if self.residential_mode not in ('rule', 'global'):
            _error('住宅代理模式无效', field='$.residential.mode', code='mode')
        if not self.residential_enabled and self.normal_mode == 'global':
            if not _group_safe(model, self.normal_front):
                _error('全局模式需要有效的前置节点，请在当前订阅中重新选择。',
                       field=None, code='front')
        apps = normalize_apps(self.apps, self.path_validator, require_existing=True)
        self._validated_apps = apps
        firefox_apps = [app for app in apps if app.get('adapter') == FIREFOX_ADAPTER]
        self.firefox_bound = bool(firefox_apps)
        if len(firefox_apps) > 1:
            _error('同一时间只能绑定一个 Firefox 个人配置。',
                   field='$.apps', code='firefox')
        if not self.residential_enabled:
            return apps, []
        profile = profile_validate_loaded(self.profile)
        if profile is None:
            _error('请先保存住宅代理配置', field='$.residential.profile', code='profile')
        self._validated_profile = profile
        if profile.get('engine') == 'xray':
            if not self.follow_selection or self.residential_front not in model.proxy_names():
                _error('Xray 住宅需要先在节点页选一个具体前置节点。', field=None, code='xray_front')
        for group in model.proxy_groups:
            if group.get('include-all') or group.get('include-all-proxies'):
                _error('订阅策略组自动包含全部代理，无法隔离生成的住宅出口，已拒绝开启住宅。',
                       field='$.proxy-groups', code='front')
        has_residential_app = any(app['policy'] == 'residential' for app in apps)
        if self.follow_selection or self.residential_mode == 'global' or has_residential_app or firefox_apps:
            if not _group_safe(model, self.residential_front):
                _error('请在首页选择有效代理节点，住宅 IP 将跟随该节点。',
                       field='$.residential.front', code='front')
        self._validate_rule_targets(model)
        return apps, []

    def _validate_rule_targets(self, model):
        if self.residential_mode == 'rule':
            all_rules = list(model.rules)
            for rules in model.sub_rules.values():
                all_rules.extend(rules)
            for rule in all_rules:
                if not isinstance(rule, str):
                    continue
                meta = config_model.rule_metadata(rule)
                if meta['kind'] == 'SUB-RULE':
                    continue
                target = meta['target'].strip()
                if target == 'GLOBAL':
                    _error('规则目标 GLOBAL 不能作为住宅链路前置。',
                           field='$.rules', code='front')
                if target in config_model.BUILTIN_TARGETS:
                    continue
                if target.startswith(RESIDENTIAL_PREFIX):
                    _error('规则包含保留目标，无法启用住宅链。', field='$.rules', code='reserved')
                # Once the user has chosen a node, the original group is no
                # longer a dialer. Only the actual next hop needs to be safe.
                if not self.follow_selection and not _group_safe(model, target):
                    _error('默认分流策略组可能指向 DIRECT/动态组，无法安全串接住宅出口。',
                           field='$.rules', code='front')
        if self.residential_mode == 'global' or any(
                app['policy'] == 'residential' for app in self.apps):
            front = self.residential_front
            if front in config_model.BUILTIN_TARGETS or front.startswith(RESIDENTIAL_PREFIX):
                _error('请在首页选择有效节点', field='$.residential.front', code='front')

    def _callback_rules(self, extra_ports=()):
        excluded = set(self.own_ports)
        if isinstance(self.port, int):
            excluded.add(self.port)
        excluded.update(extra_ports)
        ports = sorted(
            port for port in excluded
            if port in (80, 443) or 1024 <= port <= 65535)
        terms = ['NETWORK,TCP', 'DOMAIN,localhost',
                 'IP-CIDR,127.0.0.1/32,no-resolve',
                 'DST-PORT,' + routing.CALLBACK_PORTS]
        for port in ports:
            terms.append('NOT,((DST-PORT,{}))'.format(port))
        allow = 'AND,(' + ','.join('(' + term + ')' for term in terms) + '),DIRECT'
        return [allow, 'DOMAIN,localhost,REJECT']

    def _proxy_node(self, name, profile, dialer):
        if self.xray is not None:
            if dialer != self.xray.front or name != FRONT_EXIT_NAME:
                _error('Xray 住宅前置不一致。', code='front')
            return self.xray.proxy(name)
        kind = profile['type']
        node = {
            'name': name,
            'type': 'socks5' if kind == 'socks5' else 'http',
            'server': profile['server'],
            'port': int(profile['port']),
            'udp': False,
            'dialer-proxy': dialer,
        }
        if kind == 'https':
            node['tls'] = True
            node['sni'] = profile['server']
            node['skip-cert-verify'] = False
        if profile.get('username'):
            node['username'] = profile['username']
            node['password'] = profile.get('password', '')
        return node

    def _chain_node(self, target, profile):
        if target in self._chain_names:
            return self._chain_names[target]
        name = '__rh_home_rule_{}'.format(len(self._chain_names))
        self._chain_names[target] = name
        self._chain_nodes.append(self._proxy_node(name, profile, target))
        if target in self.model.groups():
            self.chain_group_targets.add(target)
        return name

    def _front_chain(self, profile):
        if FRONT_EXIT_NAME not in self._chain_names:
            if self.residential_front in self.model.groups():
                self.chain_group_targets.add(self.residential_front)
            self._chain_names[FRONT_EXIT_NAME] = FRONT_EXIT_NAME
            self._chain_nodes.append(self._proxy_node(
                FRONT_EXIT_NAME, profile, self.residential_front))
        return FRONT_EXIT_NAME

    def _make_firefox_listener(self, profile):
        excluded = set(self.own_ports)
        if self.xray:
            excluded.update((self.xray.ingress, self.xray.upstream))
        if isinstance(self.port, int):
            excluded.add(self.port)
        if self.listener_factory is not None:
            entry = copy.deepcopy(self.listener_factory())
        else:
            entry = {
                'name': FIREFOX_LISTENER_PREFIX + secrets.token_hex(8),
                'type': 'http', 'listen': '127.0.0.1',
                'port': _free_loopback_port(excluded),
                'users': [{'username': 'browser',
                           'password': secrets.token_hex(24)}],
            }
        if not isinstance(entry, dict):
            _error('Firefox 专用入口创建失败。', field='$.residential.firefox', code='firefox')
        entry.setdefault('type', 'http')
        entry.setdefault('listen', '127.0.0.1')
        entry.setdefault('users', [{'username': 'browser',
                                    'password': secrets.token_hex(24)}])
        port = entry.get('port')
        if (not isinstance(entry.get('name'), str)
                or not re.fullmatch(r'RelayHarbor-[a-f0-9]{16}', entry['name'])
                or entry.get('type') != 'http' or entry.get('listen') != '127.0.0.1'
                or isinstance(port, bool) or not isinstance(port, int)
                or not 1 <= port <= 65535 or port in excluded or port == 18758):
            _error('Firefox 专用入口参数无效。', field='$.residential.firefox', code='firefox')
        users = entry.get('users')
        if (not isinstance(users, list) or len(users) != 1 or not isinstance(users[0], dict)
                or not isinstance(users[0].get('username'), str) or not users[0]['username']
                or not isinstance(users[0].get('password'), str) or not users[0]['password']):
            _error('Firefox 专用入口认证无效。', field='$.residential.firefox', code='firefox')
        entry['proxy'] = FRONT_EXIT_NAME
        return entry

    def _transform_rule_list(self, rules, profile, *, redirect=True):
        result = []
        for rule in rules:
            meta = config_model.rule_metadata(rule)
            if meta['kind'] == 'SUB-RULE':
                result.append(rule)
                continue
            target = meta['target'].strip()
            if target in _BYPASS_TARGETS or target == 'GLOBAL':
                result.append(rule)
                continue
            if target.startswith(RESIDENTIAL_PREFIX):
                _error('规则包含保留目标', field='$.rules', code='reserved')
            if not redirect:
                result.append(rule)
                continue
            name = (self._front_chain(profile) if self.follow_selection
                    else self._chain_node(target, profile))
            result.append(_replace_rule_target(rule, name))
            # Mihomo may skip a non-UDP outbound for UDP; catch the same match
            # with REJECT so unsupported UDP can never fall through to DIRECT.
            result.append(_replace_rule_target(rule, 'REJECT'))
        return result

    def compile(self, model):
        apps, _ = self._validate(model)
        profile = self._validated_profile if self.residential_enabled else None
        if profile and profile.get('engine') == 'xray' and self.xray is None:
            excluded = {*self.own_ports, self.port, profile['port']}
            ingress = _free_loopback_port(excluded)
            self.xray = xray_home.Home(self.residential_front, ingress,
                                       _free_loopback_port(excluded | {ingress}))
        if self.isolated_check and profile and not self.xray and not self.check_listener:
            # Only the short-lived diagnostic instance needs a private native front listener.
            excluded = {*self.own_ports, self.port, profile['port']}
            self.check_listener = xray_home.Home(self.residential_front, None, _free_loopback_port(excluded))
        base = routing.compile_subscription(model, self.port)
        # Reset generated state for deterministic recompilation.
        self._chain_nodes = []
        self._chain_names = {}
        self.chain_group_targets = set()
        self.firefox_listener = None
        process_apps = [app for app in apps if app.get('adapter') != FIREFOX_ADAPTER]
        firefox_apps = [app for app in apps if app.get('adapter') == FIREFOX_ADAPTER]
        prefix = []
        original_apps = [app for app in process_apps if app['policy'] == 'original']
        residential_apps = [app for app in process_apps if app['policy'] == 'residential']
        original_subs = _clone_original_branch(model) if original_apps else {}
        listener = None
        if firefox_apps and self.residential_enabled:
            self._front_chain(profile)
            listener = self._make_firefox_listener(profile)
            self.firefox_listener = copy.deepcopy(listener)
        callback_rules = []
        if self.residential_enabled or process_apps:
            ports = [listener['port']] if listener else []
            if self.xray:
                ports.extend((self.xray.ingress, self.xray.upstream))
            if self.check_listener:
                ports.append(self.check_listener.upstream)
            callback_rules = self._callback_rules(extra_ports=ports)
            prefix.extend(callback_rules)
        if self.residential_enabled:
            for app in process_apps:
                path = app['path']
                if app['policy'] == 'original':
                    prefix.append('SUB-RULE,(PROCESS-PATH,' + path + '),' + ORIGINAL_SUBREPORT)
                    prefix.append('PROCESS-PATH,' + path + ',REJECT')
                else:
                    chain = self._front_chain(profile)
                    prefix.append('PROCESS-PATH,' + path + ',' + chain)
                    prefix.append('PROCESS-PATH,' + path + ',REJECT')
        else:
            for app in process_apps:
                path = app['path']
                if app['policy'] == 'original':
                    prefix.append('SUB-RULE,(PROCESS-PATH,' + path + '),' + ORIGINAL_SUBREPORT)
                prefix.append('PROCESS-PATH,' + path + ',REJECT')
        if self.residential_enabled and self.residential_mode == 'rule':
            transformed_top = self._transform_rule_list(model.rules, profile)
            transformed_subs = {
                name: self._transform_rule_list(rules, profile)
                for name, rules in model.sub_rules.items()}
            rules = prefix + transformed_top
            sub_rules = {}
            sub_rules.update(transformed_subs)
            sub_rules.update(original_subs)
        elif self.residential_enabled and self.residential_mode == 'global':
            chain = self._front_chain(profile)
            rules = prefix + list(routing.local_rules(self.local_networks)) + [
                'NETWORK,TCP,' + chain, 'MATCH,REJECT']
            sub_rules = dict(original_subs)
        elif self.normal_mode == 'rule':
            rules = prefix + list(model.rules)
            sub_rules = {}
            sub_rules.update(copy.deepcopy(model.sub_rules))
            sub_rules.update(original_subs)
        elif self.normal_mode == 'global':
            rules = prefix + list(routing.local_rules(self.local_networks)) + [
                'NETWORK,TCP,' + self.normal_front, 'MATCH,REJECT']
            sub_rules = dict(original_subs)
        else:  # normal direct
            rules = prefix + list(routing.local_rules(self.local_networks)) + [
                'NETWORK,TCP,DIRECT', 'MATCH,REJECT']
            sub_rules = dict(original_subs)
        payload = copy.deepcopy(base)
        payload['rules'] = rules
        if sub_rules:
            payload['sub-rules'] = sub_rules
        else:
            payload.pop('sub-rules', None)
        if callback_rules:
            hosts = copy.deepcopy(payload.get('hosts') or {})
            local_names = [name for name in hosts
                           if isinstance(name, str) and name.lower().rstrip('.') == 'localhost']
            for name in local_names:
                values = hosts[name] if isinstance(hosts[name], list) else [hosts[name]]
                if any(value != '127.0.0.1' for value in values):
                    _error('订阅 hosts 中的 localhost 映射与回环回调冲突。',
                           field='$.hosts', code='conflict')
            if not local_names:
                hosts['localhost'] = '127.0.0.1'
            payload['hosts'] = hosts
        if self._chain_nodes:
            payload['proxies'] = copy.deepcopy(list(model.proxies)) + self._chain_nodes
            # Mihomo's implicit GLOBAL selector includes every proxy. Keep
            # internal residential hops out of it, even on the control API.
            payload.setdefault('proxy-groups', []).append(
                {'name': 'GLOBAL', 'type': 'select', 'proxies': ['REJECT']})
        if listener is not None:
            payload['listeners'] = [copy.deepcopy(listener)]
        elif firefox_apps:
            # Explicitly clear any previous dedicated inbound while the
            # residential Firefox profile remains bound but disabled.
            payload['listeners'] = []
        if self.xray:
            if not self._chain_nodes:
                _error('没有可用的住宅代理规则。', code='front')
            payload.setdefault('listeners', []).append(self.xray.listener())
        if self.check_listener:
            payload.setdefault('listeners', []).append(self.check_listener.listener())
        if process_apps:
            payload['find-process-mode'] = 'always'
        self.payload = payload
        return payload

    def before_load(self, host):
        if self.xray:
            self._mihomo_pid = host.pid
            self.xray.timeline = getattr(host, 'timeline', None)
            self.xray.start(self._validated_profile)

    def verify(self, model, actual_rules):
        if not isinstance(self.payload, dict):
            _error('缺少当前编译结果，不能确认配置。', field='$', code='readback')
        expected = SimpleNamespace(rules=list(self.payload.get('rules', [])))
        import subscriptions
        subscriptions._verify_rules(expected, actual_rules)
        # Also called by ConfigSession._restore when a new front fails.
        if self.xray:
            self.xray.verify(self._mihomo_pid)

    def validate_live_groups(self, model, groups):
        self.verify_live_groups(model, groups)

    def verify_live_groups(self, model, groups):
        if not isinstance(groups, dict):
            _error('策略组回读缺失，不能确认住宅链路。', field='$', code='readback')
        for name in sorted(self.chain_group_targets):
            self._resolve_live_group(name, groups, set(), model)

    def atlas_dialers(self):
        """Only policy labels, never the credentials or endpoints of the generated proxies."""
        if self.xray:
            return {FRONT_EXIT_NAME: self.xray.front}
        return {item['name']: item['dialer-proxy'] for item in self._chain_nodes}

    def validate_live_chain(self, model, groups, proxies):
        if self.xray:
            self.xray.verify(self._mihomo_pid)
        self.verify_live_groups(model, groups)
        if not self._chain_nodes:
            return
        if not isinstance(proxies, dict):
            _error('代理列表回读缺失，不能确认住宅出口。', field='$', code='readback')
        if self.firefox_listener is not None and FRONT_EXIT_NAME not in proxies:
            _error('Firefox 专用入口的住宅出口未出现在内核代理列表，拒绝保持。',
                   field='$', code='readback')
        chain_names = set(node['name'] for node in self._chain_nodes)
        for node in self._chain_nodes:
            item = proxies.get(node['name'])
            if not isinstance(item, dict):
                _error('住宅链出口未出现在内核代理列表，拒绝保持。',
                       field='$', code='readback')
        for name, item in proxies.items():
            if not isinstance(item, dict):
                continue
            members = item.get('all')
            if isinstance(members, list) and any(m in chain_names for m in members):
                _error('住宅链出口不应出现在普通策略组中。',
                       field='$.proxy-groups', code='readback')

    def _resolve_live_group(self, name, groups, seen, model):
        if name in seen:
            _error('策略组选择形成循环，不能确认住宅链路。', field='$', code='readback')
        seen = set(seen)
        seen.add(name)
        if name in config_model.BUILTIN_TARGETS or name.startswith(RESIDENTIAL_PREFIX):
            _error('默认分流组解析到 DIRECT/保留目标，住宅链路拒绝保持。',
                   field='$', code='readback')
        item = groups.get(name)
        if not isinstance(item, dict):
            # Concrete proxy nodes are not returned by /proxies group mapping.
            if name in set(model.proxy_names()):
                return name
            _error('住宅链路引用的前置节点不可用。', field='$', code='readback')
        members = item.get('all')
        if not isinstance(members, list) or not members:
            _error('住宅链路引用的策略组为空。', field='$', code='readback')
        now = item.get('now')
        if not isinstance(now, str) or now not in members:
            _error('住宅链路策略组缺少可核验的当前选择。', field='$', code='readback')
        return self._resolve_live_group(now, groups, seen, model)


def app_public_list(config, path_validator):
    rows = []
    for app in config.get('apps', []):
        path = app.get('path', '')
        try:
            missing = not path_validator(path)
        except Exception:
            missing = True
        adapter = app.get('adapter') or ''
        ff = config.get('firefox') if adapter == FIREFOX_ADAPTER else None
        rows.append({'path': path, 'name': path.rsplit('\\', 1)[-1],
                     'policy': app.get('policy', 'original'),
                     'policyLabel': ('仅住宅 IP' if app.get('policy') == 'residential'
                                     else '原订阅规则'),
                     'missing': missing, 'adapter': adapter,
                     'firefoxBound': isinstance(ff, dict),
                     'directory': ff.get('directory', '') if isinstance(ff, dict) else ''})
    return rows


def validate_loaded_config_for_use(config, path_validator):
    """Validate persisted apps and profile before compiling or changing policy."""
    if not isinstance(config, dict):
        raise StoreError('住宅/应用配置损坏。')
    apps = normalize_apps(config.get('apps', []), path_validator, require_existing=True)
    profile = profile_validate_loaded(config.get('profile'))
    _check_firefox_record(config.get('firefox'), apps)
    return apps, profile
