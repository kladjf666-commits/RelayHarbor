"""Restricted Clash Meta YAML model and normalization.

The raw subscription, normalized model and runtime payload are separate values.
YAML is parsed with the offline PyYAML prepared by the user; no fallback parser
is implemented here.  Normalization and validation are pure functions over the
parsed mapping so they can be developed and tested without the parser.
"""
import copy
import graphlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import subscription_links
try:
    import rh_pyyaml as yaml
except ImportError:
    yaml = None

MAX_SOURCE_BYTES = 4 * 1024 * 1024
MAX_DEPTH = 32
MAX_NODES = 200000
MAX_ALIASES = 32
MAX_PROXIES = 5000
MAX_GROUPS = 1000
MAX_RULES = 10000
MAX_SUBRULES = 256
MAX_NAME_LENGTH = 128
MAX_RULE_LENGTH = 4096
MAX_FILTER_LENGTH = 1024
DEFAULT_GROUP = 'RelayHarbor'

BUILTIN_TARGETS = frozenset({
    'DIRECT', 'REJECT', 'REJECT-DROP', 'PASS', 'PASS-RULE', 'COMPATIBLE', 'GLOBAL',
})
RESERVED_PREFIXES = (
    'RH_Original', 'RH_Only_Deny', 'RH_Default_', '__rh2_exit_', '__relayharbor_exit_',
    '__relayharbor_dial_', '__rh_home_',
)
ROOT_FIELDS = frozenset({
    'mode', 'proxies', 'proxy-groups', 'rules', 'sub-rules',
    'proxy-providers', 'rule-providers', 'dns', 'hosts',
})
GROUP_FIELDS = frozenset({
    'name', 'type', 'proxies', 'use', 'include-all', 'include-all-proxies',
    'include-all-providers', 'filter', 'exclude-filter', 'exclude-type', 'url',
    'interval', 'timeout', 'lazy', 'expected-status', 'strategy',
    'disable-udp', 'hidden', 'max-failed-times',
})
GROUP_TYPES = frozenset({'select', 'url-test', 'fallback', 'load-balance', 'relay'})
DNS_FIELDS = frozenset({
    'enable', 'ipv6', 'enhanced-mode', 'fake-ip-range', 'fake-ip-filter',
    'use-hosts', 'use-system-hosts', 'nameserver', 'fallback',
    'default-nameserver', 'nameserver-policy', 'proxy-server-nameserver',
    'direct-nameserver', 'fallback-filter', 'respect-rules',
})
DNS_BOOL_FIELDS = frozenset({'enable', 'ipv6', 'use-hosts', 'use-system-hosts', 'respect-rules'})
DNS_LIST_FIELDS = frozenset({
    'fake-ip-filter', 'nameserver', 'fallback', 'default-nameserver',
    'proxy-server-nameserver', 'direct-nameserver',
})
RULE_LOGIC = frozenset({
    'NOT', 'AND', 'OR', 'SUB-RULE', 'DOMAIN-REGEX', 'PROCESS-NAME-REGEX',
    'PROCESS-PATH-REGEX',
})
RULE_TYPES = RULE_LOGIC | frozenset({
    'MATCH', 'FINAL', 'DOMAIN', 'DOMAIN-SUFFIX', 'DOMAIN-KEYWORD', 'DOMAIN-WILDCARD',
    'IP-CIDR', 'IP-CIDR6', 'IP-SUFFIX', 'SRC-IP-CIDR', 'SRC-IP-SUFFIX', 'DST-PORT',
    'SRC-PORT', 'PROCESS-NAME', 'PROCESS-PATH', 'NETWORK', 'DSCP', 'IN-PORT',
    'IN-TYPE', 'IN-USER', 'IN-NAME', 'UID', 'RULE-SET',
})
# Only ordinary network outbounds. In particular, do not pass local file,
# interface, executable, or provider options through to an arbitrary adapter.
PROXY_TYPES = frozenset({
    'http', 'socks5', 'ss', 'ssr', 'trojan', 'vmess', 'vless', 'hysteria',
    'hysteria2', 'tuic', 'snell', 'anytls', 'mieru', 'sudoku', 'trusttunnel',
})
PROXY_FIELDS = frozenset("""
    name type server port username password udp tls skip-cert-verify sni servername
    alpn fingerprint client-fingerprint tfo mptcp ip-version smux cipher uuid
    alterId alter-id network flow packet-encoding xudp encryption global-padding
    authenticated-length ws-opts http-opts h2-opts grpc-opts reality-opts xhttp-opts
    ws-path ws-headers plugin plugin-opts obfs obfs-param obfs-password protocol
    protocol-param protocol-version up down auth auth-str ports hop-interval
    recv-window-conn recv-window disable-mtu-discovery fast-open token heartbeat-interval
    disable-sni reduce-rtt request-timeout udp-relay-mode congestion-controller
    max-udp-relay-packet-size version psk idle-session-check-interval
    idle-session-timeout min-idle-session padding transport multiplexing
""".split())
_ROOT_LABELS = ROOT_FIELDS | frozenset({
    'secret', 'script', 'external-controller', 'external-ui', 'mixed-port', 'port',
    'tun', 'listeners', 'allow-lan', 'bind-address', 'geo-auto-update',
})


class ConfigError(ValueError):
    """A sanitized configuration error. Values and credentials are never included."""

    def __init__(self, message, *, field=None, code='invalid'):
        self.message = message
        # Source-controlled keys may themselves be URLs or credentials.
        if field and field.startswith('$.'):
            root = re.split(r'[.\[]', field[2:], maxsplit=1)[0]
            if root not in _ROOT_LABELS:
                field = '$'
            elif not re.fullmatch(r'\$\.[\w-]+(?:\[\d+\])?(?:\.(?:name|type|port|server|'
                                  r'proxies|use|payload|rules)(?:\[\d+\])?)*', field):
                field = '$.' + root
        self.field = field
        self.code = code
        text = message if not field else '{}（字段 {}）'.format(message, field)
        super().__init__(text)


class ParserUnavailable(ConfigError):
    def __init__(self, message='离线 YAML 解析器不可用。', *, field=None, code='parser_unavailable'):
        super().__init__(message, field=field, code=code)


class ProviderCacheMissing(ConfigError):
    def __init__(self, message='提供器缺少受管本地缓存；本轮不联网获取。', *, field=None):
        super().__init__(message, field=field, code='provider_cache')


@dataclass
class ConfigModel:
    """Normalized, validated configuration; independent of the raw snapshot."""
    proxies: list
    proxy_groups: list
    rules: list
    sub_rules: dict
    proxy_providers: dict
    rule_providers: dict
    dns: object
    hosts: object
    generated_group: object = None
    needs_country: bool = False
    needs_sites: bool = False

    def groups(self):
        return {group['name']: group for group in self.proxy_groups}

    def provider_members(self, name):
        provider = self.proxy_providers.get(name)
        if not provider:
            return []
        return [proxy['name'] for proxy in provider.get('payload', [])
                if isinstance(proxy, dict) and isinstance(proxy.get('name'), str)]

    def proxy_names(self):
        names = [proxy['name'] for proxy in self.proxies]
        for name in self.proxy_providers:
            names.extend(self.provider_members(name))
        return names

    def expected_group_members(self, group):
        names = list(group.get('proxies', []))
        for provider in group.get('use', []):
            names.extend(self.provider_members(provider))
        if group.get('include-all') or group.get('include-all-proxies'):
            names.extend(proxy['name'] for proxy in self.proxies)
        if group.get('include-all') or group.get('include-all-providers'):
            for provider in self.proxy_providers:
                names.extend(self.provider_members(provider))
        seen = set()
        ordered = []
        for name in names:
            if name not in seen:
                ordered.append(name)
                seen.add(name)
        return ordered

    def to_dict(self):
        result = {
            'proxies': copy.deepcopy(self.proxies),
            'proxy-groups': copy.deepcopy(self.proxy_groups),
            'rules': list(self.rules),
            'sub-rules': copy.deepcopy(self.sub_rules),
            'proxy-providers': copy.deepcopy(self.proxy_providers),
        }
        if self.rule_providers:
            result['rule-providers'] = copy.deepcopy(self.rule_providers)
        if self.dns is not None:
            result['dns'] = copy.deepcopy(self.dns)
        if self.hosts is not None:
            result['hosts'] = copy.deepcopy(self.hosts)
        return result


def parser_available():
    return yaml is not None


def _require_parser():
    if yaml is None:
        raise ParserUnavailable(
            '内置 YAML 解析器缺失，请检查 rh_pyyaml 目录并重新构建。')
    return yaml


def validate_tree(value):
    """Reject non-basic objects, non-string keys, cycles and excessive structure."""
    count = 0
    text_size = 0

    def walk(node, depth, active):
        nonlocal count, text_size
        count += 1
        if count > MAX_NODES:
            raise ConfigError('配置节点数量超过限制。', field='$', code='node_limit')
        if depth > MAX_DEPTH:
            raise ConfigError('YAML 嵌套层级超过限制。', field='$', code='depth_limit')
        if isinstance(node, str):
            text_size += len(node)
            if text_size > 2 * MAX_SOURCE_BYTES:
                raise ConfigError('展开后的 YAML 文本超过限制。', field='$', code='size')
            if '\x00' in node or re.search(r'[\ud800-\udfff]', node):
                raise ConfigError('文本包含无效字符。', field='$', code='encoding')
            return
        if node is None:
            return
        if isinstance(node, bool):
            return
        if isinstance(node, int):
            return
        if isinstance(node, float):
            if not math.isfinite(node):
                raise ConfigError('YAML 数值必须是有限数。', field='$', code='type')
            return
        if isinstance(node, list):
            ident = id(node)
            if ident in active:
                raise ConfigError('YAML 别名不能形成循环。', field='$', code='cycle')
            active.add(ident)
            try:
                for item in node:
                    walk(item, depth + 1, active)
            finally:
                active.remove(ident)
            return
        if isinstance(node, dict):
            ident = id(node)
            if ident in active:
                raise ConfigError('YAML 别名不能形成循环。', field='$', code='cycle')
            active.add(ident)
            try:
                for key, item in node.items():
                    if not isinstance(key, str):
                        raise ConfigError('YAML 字段名必须是字符串。', field='$', code='type')
                    walk(key, depth + 1, active)
                    walk(item, depth + 1, active)
            finally:
                active.remove(ident)
            return
        raise ConfigError('包含不支持的数据类型。', field='$', code='type')

    walk(value, 0, set())


def parse_source(data):
    """Parse constrained YAML without network or fallback parser."""
    if isinstance(data, str):
        try:
            raw = data.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise ConfigError('订阅文本不是有效 Unicode。', field='$', code='encoding') from exc
        text = data.lstrip('\ufeff')
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        text = None
    else:
        raise ConfigError('订阅内容必须是文本或字节。', field='$', code='type')
    if len(raw) > MAX_SOURCE_BYTES:
        raise ConfigError('订阅内容超过大小限制。', field='$', code='size')
    if text is None:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError as exc:
            raise ConfigError('订阅内容不是有效的 UTF-8。', field='$', code='encoding') from exc
    module = _require_parser()
    try:
        text = subscription_links.unpack(text, MAX_PROXIES)
    except subscription_links.FormatError as exc:
        raise ConfigError(str(exc), code='format') from None
    if isinstance(text, list):
        validate_tree(text)
        return text
    try:
        from rh_pyyaml.events import (
            AliasEvent, MappingEndEvent, MappingStartEvent, NodeEvent,
            SequenceEndEvent, SequenceStartEvent,
        )
        from rh_pyyaml.nodes import MappingNode
    except ImportError as exc:
        raise ParserUnavailable('离线 YAML 解析器组件不完整。') from exc

    depth = 0
    nodes = 0
    aliases = 0
    try:
        for event in module.parse(text, Loader=module.SafeLoader):
            if isinstance(event, (MappingStartEvent, SequenceStartEvent)):
                depth += 1
                nodes += 1
                if depth > MAX_DEPTH:
                    raise ConfigError('YAML 嵌套层级超过限制。', field='$', code='depth_limit')
                if nodes > MAX_NODES:
                    raise ConfigError('配置节点数量超过限制。', field='$', code='node_limit')
            elif isinstance(event, (MappingEndEvent, SequenceEndEvent)):
                depth = max(0, depth - 1)
            elif isinstance(event, NodeEvent):
                nodes += 1
                if nodes > MAX_NODES:
                    raise ConfigError('配置节点数量超过限制。', field='$', code='node_limit')
            if isinstance(event, AliasEvent):
                aliases += 1
                if aliases > MAX_ALIASES:
                    raise ConfigError('YAML 别名数量超过限制。', field='$', code='alias_limit')
    except ConfigError:
        raise
    except module.YAMLError:
        raise ConfigError('YAML 内容无法解析。', field='$', code='yaml') from None
    except RecursionError as exc:
        raise ConfigError('YAML 嵌套层级超过限制。', field='$', code='depth_limit') from exc
    except MemoryError as exc:
        raise ConfigError('订阅内容过大。', field='$', code='size') from exc

    class RestrictedLoader(module.SafeLoader):
        def construct_mapping(self, node, deep=False):
            if not isinstance(node, MappingNode):
                raise ConfigError('YAML 映射格式无效。', field='$', code='yaml')
            mapping = {}
            for key_node, value_node in node.value:
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, str):
                    raise ConfigError('YAML 字段名必须是字符串。', field='$', code='type')
                if key == '<<':
                    raise ConfigError('不支持 YAML 合并键。', field='$', code='yaml')
                if key in mapping:
                    raise ConfigError('YAML 字段重复。', field='$.' + key, code='duplicate')
                mapping[key] = self.construct_object(value_node, deep=deep)
            return mapping

    try:
        value = module.load(text, Loader=RestrictedLoader)
    except ConfigError:
        raise
    except module.YAMLError:
        raise ConfigError('YAML 内容无法解析。', field='$', code='yaml') from None
    except RecursionError as exc:
        raise ConfigError('YAML 嵌套层级超过限制。', field='$', code='depth_limit') from exc
    except MemoryError as exc:
        raise ConfigError('订阅内容过大。', field='$', code='size') from exc
    except Exception:
        raise ConfigError('YAML 内容无法解析。', field='$', code='yaml') from None
    validate_tree(value)
    return value


def parse_and_normalize(data):
    return normalize(parse_source(data))


def _error(field, message, code='invalid'):
    raise ConfigError(message, field=field, code=code)


def _validate_name(name, field, *, reserved=True):
    if not isinstance(name, str) or not name:
        _error(field, '名称必须是非空字符串', 'name')
    if len(name) > MAX_NAME_LENGTH:
        _error(field, '名称超过长度限制', 'name')
    if name != name.strip() or any(ord(ch) < 32 or ch in ',\r\n\t' for ch in name):
        _error(field, '名称包含不允许的空白或字符', 'name')
    if reserved:
        if name.upper() in BUILTIN_TARGETS:
            _error(field, '名称与保留目标冲突', 'reserved')
        if any(name.startswith(prefix) for prefix in RESERVED_PREFIXES):
            _error(field, '名称与保留前缀冲突', 'reserved')
    return name


def _target_syntax(name, field, *, provider=False):
    if not isinstance(name, str) or not name:
        _error(field, '目标名称必须是非空字符串', 'target')
    if len(name) > MAX_NAME_LENGTH:
        _error(field, '目标名称超过长度限制', 'target')
    if name != name.strip() or any(ord(ch) < 32 or ch in ',\r\n\t' for ch in name):
        _error(field, '目标名称包含不允许的空白或字符', 'target')
    if not provider and name in BUILTIN_TARGETS:
        return name
    if any(name.startswith(prefix) for prefix in RESERVED_PREFIXES):
        _error(field, '目标名称与保留前缀冲突', 'reserved')
    return name


def _mapping(value, field):
    if not isinstance(value, dict):
        _error(field, '必须是映射', 'type')
    return value


def _list(value, field):
    if not isinstance(value, list):
        _error(field, '必须是列表', 'type')
    return value


def _validate_proxy(item, field):
    item = _mapping(item, field)
    name = _validate_name(item.get('name'), field + '.name')
    kind = item.get('type')
    if not isinstance(kind, str) or not kind.strip() or len(kind) > MAX_NAME_LENGTH:
        _error(field + '.type', '代理类型必须是非空字符串', 'type')
    if kind not in PROXY_TYPES or item.keys() - PROXY_FIELDS:
        _error(field, '不支持的节点类型或本机资源字段', 'unsupported')
    server = item.get('server')
    if not isinstance(server, str) or not server or re.search(r'[\s/\\@]', server):
        _error(field + '.server', '无效的节点服务器', 'value')
    port = item.get('port')
    if isinstance(port, str) and re.fullmatch('[0-9]{1,5}', port):
        port = int(port)
    if type(port) is not int or not 1 <= port <= 65535:
        _error(field + '.port', '无效的节点端口', 'value')
    if item.get('plugin') not in (None, 'obfs', 'v2ray-plugin', 'shadow-tls', 'restls'):
        _error(field, '不支持的节点插件', 'unsupported')
    def check_options(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key.lower() in ('file', 'script', 'command', 'external-controller',
                                   'listeners', 'tun', 'ca', 'certificate', 'private-key',
                                   'dialer-proxy', 'interface-name', 'routing-mark'):
                    _error(field, '节点选项包含本机资源字段', 'unsupported')
                check_options(child)
        elif isinstance(value, list):
            for child in value:
                check_options(child)
    check_options(item)
    return name, dict(copy.deepcopy(item), port=port)


def _validate_proxies(items, field, names):
    items = _list(items, field)
    if len(names) + len(items) > MAX_PROXIES:
        _error(field, '代理数量超过限制', 'limit')
    result = []
    for index, item in enumerate(items):
        item_field = '{}[{}]'.format(field, index)
        name, proxy = _validate_proxy(item, item_field)
        if name in names:
            _error(item_field + '.name', '代理名称重复', 'duplicate')
        names.add(name)
        result.append(proxy)
    return result


def _validate_providers(data, top_names):
    proxy_providers = {}
    provider_names = []
    provider_members = {}
    proxy_names = set(top_names)
    raw = data.get('proxy-providers')
    if raw is not None:
        raw = _mapping(raw, '$.proxy-providers')
        for name, definition in raw.items():
            field = '$.proxy-providers.' + name
            _validate_name(name, field)
            if name in provider_names or name in proxy_names:
                _error(field, '提供器名称重复或冲突', 'duplicate')
            definition = _mapping(definition, field)
            kind = definition.get('type')
            if kind != 'inline':
                raise ProviderCacheMissing(field=field + '.type')
            for key in definition:
                if key not in ('type', 'payload'):
                    _error(field + '.' + key, '不支持的提供器字段', 'unsupported')
            payload = _list(definition.get('payload'), field + '.payload')
            if len(proxy_names) + len(payload) > MAX_PROXIES:
                _error(field + '.payload', '代理数量超过限制', 'limit')
            members = []
            safe_payload = []
            for index, proxy in enumerate(payload):
                proxy_field = '{}.payload[{}]'.format(field, index)
                proxy_name, cleaned = _validate_proxy(proxy, proxy_field)
                safe_payload.append(cleaned)
                if proxy_name in proxy_names:
                    _error(proxy_field + '.name', '代理名称重复', 'duplicate')
                proxy_names.add(proxy_name)
                members.append(proxy_name)
            proxy_providers[name] = {
                'type': 'inline', 'payload': safe_payload,
            }
            provider_names.append(name)
            provider_members[name] = members
    raw_rule = data.get('rule-providers')
    if raw_rule is not None:
        raw_rule = _mapping(raw_rule, '$.rule-providers')
        if raw_rule:
            first = next(iter(raw_rule))
            raise ProviderCacheMissing(field='$.rule-providers.' + first)
    for name in provider_names:
        if name in proxy_names:
            _error('$.proxy-providers.' + name, '提供器名称与代理名称冲突', 'duplicate')

    return proxy_providers, provider_names, provider_members, proxy_names


def _validate_dns(value, field='$.dns', *, allow_geo=False):
    value = _mapping(value, field)
    for key in value:
        if key not in DNS_FIELDS:
            _error(field + '.' + key, '不支持的 DNS 字段', 'unsupported')
    for key in value:
        item = value[key]
        item_field = field + '.' + key
        if key in DNS_BOOL_FIELDS:
            if not isinstance(item, bool):
                _error(item_field, '必须是布尔值', 'type')
        elif key in DNS_LIST_FIELDS:
            if not isinstance(item, list) or any(not isinstance(x, str) for x in item):
                _error(item_field, '必须是字符串列表', 'type')
        elif key == 'enhanced-mode':
            if item not in ('fake-ip', 'redir-host'):
                _error(item_field, '不支持的 DNS 模式', 'value')
        elif key == 'fake-ip-range':
            if not isinstance(item, str):
                _error(item_field, '必须是字符串', 'type')
        elif key == 'nameserver-policy':
            item = _mapping(item, item_field)
            for domain, servers in item.items():
                if not isinstance(domain, str):
                    _error(item_field, '域名键必须是字符串', 'type')
                if isinstance(servers, str):
                    continue
                if (not isinstance(servers, list)
                        or any(not isinstance(x, str) for x in servers)):
                    _error(item_field + '.' + domain, '必须是字符串或字符串列表', 'type')
        elif key == 'fallback-filter':
            fallback = _mapping(item, item_field)
            if fallback.keys() - {'geoip', 'geoip-code', 'geosite', 'ipcidr', 'domain'}:
                _error(item_field, '不支持的 DNS 回退字段', 'unsupported')
            if 'geoip' in fallback and type(fallback['geoip']) is not bool:
                _error(item_field, 'GeoIP 开关必须是布尔值', 'type')
            if not allow_geo and ('geoip-code' in fallback or fallback.get('geoip')):
                _error(item_field, '离线模式不加载外部分流数据库', 'unsupported')
            sites = fallback.get('geosite', [])
            if (not isinstance(sites, list) or len(sites) > 64 or (sites and not allow_geo)
                    or any(not isinstance(tag, str) or not re.fullmatch(r'[A-Za-z0-9@_-]{1,64}', tag)
                           for tag in sites)):
                _error(item_field, '无效或未支持的离线域名分类', 'unsupported')
            code = fallback.get('geoip-code', 'CN')
            if not isinstance(code, str) or not re.fullmatch('[A-Za-z]{2}', code):
                _error(item_field, 'GeoIP 国家代码无效', 'value')
            for key in ('ipcidr', 'domain'):
                if key in fallback and (not isinstance(fallback[key], list)
                                        or any(not isinstance(x, str) for x in fallback[key])):
                    _error(item_field, 'DNS 回退条件必须是字符串列表', 'type')
    for key in ('fake-ip-filter', 'nameserver-policy'):
        if any(re.search(r'(?i)(?:geoip|geosite|rule-set|ip-asn)[,:]', entry)
               for entry in value.get(key, [])):
            _error(field, 'DNS 规则依赖尚未准备的外部资源', 'unsupported')
    return copy.deepcopy(value)


def _validate_hosts(value, field='$.hosts'):
    value = _mapping(value, field)
    result = {}
    for host, addresses in value.items():
        if not isinstance(host, str) or not host or host != host.strip():
            _error(field, '主机名必须是非空字符串', 'type')
        if isinstance(addresses, str):
            values = [addresses]
        elif isinstance(addresses, list) and all(isinstance(x, str) for x in addresses):
            values = addresses
        else:
            _error(field + '.' + host, '地址必须是字符串或字符串列表', 'type')
        if host.lower().rstrip('.') == 'localhost' and any(x != '127.0.0.1' for x in values):
            _error(field + '.' + host, 'localhost 映射冲突', 'conflict')
        result[host] = addresses
    return copy.deepcopy(result)


def _validate_group_definition(group, field):
    group = _mapping(group, field)
    for key in group:
        if key not in GROUP_FIELDS:
            _error(field + '.' + key, '不支持的组字段', 'unsupported')
    name = _validate_name(group.get('name'), field + '.name')
    kind = group.get('type')
    if not isinstance(kind, str) or kind not in GROUP_TYPES:
        _error(field + '.type', '不支持的组类型', 'value')
    result = copy.deepcopy(group)
    if 'proxies' in group:
        proxies = _list(group['proxies'], field + '.proxies')
        seen = set()
        for index, member in enumerate(proxies):
            _target_syntax(member, '{}.proxies[{}]'.format(field, index))
            if member in seen:
                _error('{}.proxies[{}]'.format(field, index), '组成员重复', 'duplicate')
            seen.add(member)
    if 'use' in group:
        use = _list(group['use'], field + '.use')
        for index, provider in enumerate(use):
            _validate_name(provider, '{}.use[{}]'.format(field, index))
    for key in ('include-all', 'include-all-proxies', 'include-all-providers',
                'lazy', 'disable-udp', 'hidden'):
        if key in group and not isinstance(group[key], bool):
            _error(field + '.' + key, '必须是布尔值', 'type')
    for key in ('filter', 'exclude-filter', 'exclude-type', 'url', 'strategy'):
        if key in group:
            if not isinstance(group[key], str):
                _error(field + '.' + key, '必须是字符串', 'type')
            if key in ('filter', 'exclude-filter', 'exclude-type') and len(group[key]) > MAX_FILTER_LENGTH:
                _error(field + '.' + key, '过滤表达式超过长度限制', 'limit')
    for key in ('interval', 'timeout', 'max-failed-times'):
        if key in group:
            if (isinstance(group[key], bool) or not isinstance(group[key], int)
                    or group[key] <= 0):
                _error(field + '.' + key, '必须是正整数', 'type')
    if 'expected-status' in group and not isinstance(group['expected-status'], (str, int)):
        _error(field + '.expected-status', '必须是字符串或整数', 'type')
    return name, result


def _check_expression(expr, field, depth=0):
    """Check the nested condition(s) of AND/OR/NOT/SUB-RULE without executing them."""
    if depth >= MAX_DEPTH or not expr.startswith('(') or not expr.endswith(')'):
        _error(field, '逻辑条件格式无效', 'rule')
    inner = expr[1:-1].strip()
    if inner.startswith('('):
        balance = start = 0
        for pos, char in enumerate(inner):
            if pos < start:
                continue
            if balance == 0 and char != '(':
                _error(field, '逻辑条件分隔错误', 'rule')
            balance += (char == '(') - (char == ')')
            if balance == 0:
                _check_expression(inner[start:pos + 1], field, depth + 1)
                if pos + 1 == len(inner):
                    return
                if inner[pos + 1] != ',':
                    _error(field, '逻辑条件分隔错误', 'rule')
                start = pos + 2
        _error(field, '逻辑条件括号不平衡', 'rule')
    kind, sep, body = inner.partition(',')
    if not sep or not body or kind not in RULE_TYPES - {'MATCH', 'FINAL', 'SUB-RULE', 'RULE-SET'}:
        _error(field, '不支持的逻辑条件', 'rule')
    if kind in ('AND', 'OR', 'NOT'):
        _check_expression(body, field, depth + 1)


def _parse_rule_text(rule, field):
    if not isinstance(rule, str) or not rule:
        _error(field, '规则必须是非空字符串', 'rule')
    if len(rule) > MAX_RULE_LENGTH or '\n' in rule or '\r' in rule or '\x00' in rule:
        _error(field, '规则格式或长度无效', 'rule')
    fields = rule.split(',')
    kind = fields[0].strip().upper()
    if kind == 'GEOIP':
        if len(fields) < 3 or not re.fullmatch('[A-Za-z]{2}', fields[1].strip()):
            _error(field, 'GeoIP 规则需要两位国家代码', 'rule')
    elif kind == 'GEOSITE':
        if len(fields) != 3 or not re.fullmatch('[A-Za-z0-9@_-]{1,64}', fields[1].strip()):
            _error(field, 'GeoSite 规则需要有效的离线域名分类', 'rule')
    elif kind not in RULE_TYPES:
        _error(field, '不支持的规则或缺少离线分流资源', 'rule')
    if kind in ('MATCH', 'FINAL') and len(fields) != 2:
        _error(field, '最终规则只能有一个目标', 'rule')
    if kind in ('MATCH', 'FINAL'):
        index = 1
    elif kind in RULE_LOGIC:
        index = len(fields) - 1
    else:
        index = 2
    if len(fields) <= index or index < 1:
        _error(field, '规则缺少目标', 'rule')
    target = fields[index].strip()
    if not target or fields[0].strip() == '':
        _error(field, '规则目标为空', 'rule')
    if kind in ('AND', 'OR', 'NOT', 'SUB-RULE'):
        if rule.count('(') != rule.count(')'):
            _error(field, '逻辑规则括号不平衡', 'rule')
        if kind != 'SUB-RULE' and len(fields) < 3:
            _error(field, '逻辑规则不完整', 'rule')
        _check_expression(','.join(fields[1:index]).strip(), field)
    elif kind in RULE_LOGIC and (index < 2 or not fields[1].strip()):
        _error(field, '正则规则缺少条件', 'rule')
    if kind not in RULE_LOGIC and kind not in ('MATCH', 'FINAL'):
        if len(fields) < 3 or not fields[1].strip():
            _error(field, '规则缺少条件', 'rule')
    for trailing in fields[index + 1:]:
        if trailing.strip().lower() not in ('no-resolve', 'src'):
            _error(field, '规则参数无效', 'rule')
    return kind, fields, index, target


def rule_metadata(rule):
    """Return kind, fields, target for an already validated rule string."""
    kind, fields, index, target = _parse_rule_text(rule, '$.rules')
    return {'kind': kind, 'fields': fields, 'target': target, 'index': index}


def _validate_rule(rule, field, *, known_targets, subrules, rule_providers, allow_geo):
    kind, fields, index, target = _parse_rule_text(rule, field)
    if kind == 'GEOIP' and not allow_geo:
        _error(field, '当前入口没有离线国家数据库', 'rule')
    if kind == 'GEOSITE' and not allow_geo:
        _error(field, '当前入口没有离线域名数据库', 'rule')
    if kind == 'SUB-RULE':
        if target not in subrules:
            _error(field, '引用了未知子规则', 'rule')
        return target
    if kind == 'RULE-SET':
        if len(fields) < 3:
            _error(field, 'RULE-SET 规则不完整', 'rule')
        provider = fields[1].strip()
        if not provider or provider not in rule_providers:
            _error(field, '引用了未知规则提供器', 'rule')
        if fields[2].strip() not in known_targets:
            _error(field, '规则目标未知', 'rule')
        return fields[2].strip()
    if kind in ('MATCH', 'FINAL'):
        if target not in known_targets:
            _error(field, '规则目标未知', 'rule')
        return target
    if target not in known_targets:
        _error(field, '规则目标未知', 'rule')
    return target


def _cycle_names(graph, field_map):
    try:
        graphlib.TopologicalSorter(graph).prepare()
    except graphlib.CycleError as exc:
        field = field_map.get(exc.args[1][0], '$')
        raise ConfigError('存在循环引用', field=field, code='cycle') from None


# Client preferences stay in the source snapshot and never enter the payload.
_CLIENT_PREFERENCES = frozenset({
    'port', 'mixed-port', 'socks-port', 'redir-port', 'tproxy-port',
    'allow-lan', 'bind-address', 'external-controller', 'log-level',
    'unified-delay', 'tcp-concurrent', 'ipv6',
    'find-process-mode', 'global-client-fingerprint', 'global-ua',
    'keep-alive-idle', 'keep-alive-interval', 'disable-keep-alive',
    'geodata-mode', 'geodata-loader', 'geo-auto-update', 'geo-update-interval',
    'etag-support', 'routing-mark', 'interface-name', 'inbound-tfo', 'inbound-mptcp',
    'cfw-latency-timeout', 'cfw-latency-url', 'cfw-tray-delay',
})
_CLIENT_SECTIONS = frozenset({'profile', 'sniffer', 'experimental', 'clash-for-android'})
_LEGACY_SECTIONS = {'Proxy': 'proxies', 'Proxy Group': 'proxy-groups', 'Rule': 'rules'}


def subscription_sections(parsed):
    """Project supported sections before resolving any referenced providers."""
    if not isinstance(parsed, dict):
        return parsed
    validate_tree(parsed)
    if not parsed.keys() & {'proxies', 'proxy-providers', 'Proxy'} and (
            parsed.keys() & {'message', 'msg', 'error', 'errors', 'code', 'status', 'success'}):
        raise ConfigError('服务商返回了状态或错误信息，请检查订阅有效期和 Clash / Mihomo 地址。', code='format')
    data = {}
    for index, (key, value) in enumerate(parsed.items(), 1):
        if key in _CLIENT_PREFERENCES:
            if isinstance(value, (list, dict)):
                _error('$.' + key, '客户端设置必须是标量', 'type')
            continue
        if key in _CLIENT_SECTIONS:
            if value is not None and not isinstance(value, dict):
                raise ConfigError('第 {} 个顶层字段的客户端设置必须是映射。'.format(index), code='type')
            continue
        key = _LEGACY_SECTIONS.get(key, key)
        if key == 'cfw-bypass' and isinstance(value, list) and all(isinstance(v, str) for v in value):
            continue
        if key not in ROOT_FIELDS:
            if key in _ROOT_LABELS:
                _error('$.' + key, '订阅不能设置此客户端选项', 'unsupported')
            raise ConfigError('暂不支持第 {} 个顶层字段，请使用 Clash / Mihomo 订阅或纯节点列表。'.format(index),
                              code='unsupported')
        if key in data:
            _error('$.' + key, '新旧格式的订阅字段重复', 'duplicate')
        data[key] = value
    return data


def normalize_subscription(parsed):
    return normalize(subscription_sections(parsed), allow_geo=True)


def normalize(parsed, *, allow_geo=False):
    """Validate and normalize parsed data into a ConfigModel."""
    validate_tree(parsed)
    node_only = False
    if isinstance(parsed, list):
        data = {'proxies': parsed}
        node_only = True
    elif isinstance(parsed, dict):
        data = parsed
    else:
        raise ConfigError('订阅没有返回可识别的配置或节点列表，请检查订阅有效期并使用 Clash / Mihomo 订阅地址。', code='type')
    for key in data:
        if key not in ROOT_FIELDS:
            _error('$.' + key, '不支持的顶层字段', 'unsupported')
    if 'mode' in data:
        mode = data['mode']
        if not isinstance(mode, str) or mode.lower() not in ('rule', 'global', 'direct'):
            _error('$.mode', '不支持的模式', 'value')

    proxy_names = set()
    proxies = []
    if 'proxies' in data:
        proxies = _validate_proxies(data['proxies'], '$.proxies', proxy_names)
    elif not node_only:
        proxies = []
    proxy_providers, provider_names, provider_members, all_proxy_names = _validate_providers(
        data, proxy_names)

    rule_providers = {}

    raw_groups = data.get('proxy-groups', [])
    raw_groups = _list(raw_groups, '$.proxy-groups')
    if len(raw_groups) > MAX_GROUPS:
        _error('$.proxy-groups', '组数量超过限制', 'limit')
    groups = []
    group_names = set()
    group_fields = {}
    generated_default = False
    if raw_groups:
        for index, raw_group in enumerate(raw_groups):
            field = '$.proxy-groups[{}]'.format(index)
            name, group = _validate_group_definition(raw_group, field)
            if name in group_names or name in all_proxy_names or name in provider_names:
                _error(field + '.name', '组名称重复或冲突', 'duplicate')
            group_names.add(name)
            groups.append(group)
            group_fields[name] = field
    else:
        if proxies:
            taken = set(all_proxy_names) | set(provider_names) | set(BUILTIN_TARGETS)
            base = DEFAULT_GROUP
            candidate = base
            suffix = 1
            while candidate in taken:
                suffix += 1
                candidate = '{} {}'.format(base, suffix)
            groups = [{
                'name': candidate, 'type': 'select',
                'proxies': [proxy['name'] for proxy in proxies],
            }]
            group_names.add(candidate)
            group_fields[candidate] = '$.proxy-groups[0]'
            generated_default = True

    known_targets = set(BUILTIN_TARGETS) | set(all_proxy_names) | set(group_names)
    for group in groups:
        field = group_fields[group['name']]
        for index, provider in enumerate(group.get('use', [])):
            if provider not in proxy_providers:
                _error('{}.use[{}]'.format(field, index), '引用了未知提供器', 'provider')
        if 'proxies' in group:
            for index, member in enumerate(group['proxies']):
                if member not in known_targets:
                    _error('{}.proxies[{}]'.format(field, index), '引用了未知目标', 'target')
        has_include = any(group.get(key) for key in (
            'include-all', 'include-all-proxies', 'include-all-providers'))
        if not group.get('proxies') and not group.get('use') and not has_include:
            _error(field, '组没有任何成员', 'empty')
        if group.get('use') and all(not provider_members.get(name) for name in group['use']) \
                and not group.get('proxies') and not has_include:
            _error(field, '组没有任何成员', 'empty')
    graph = {name: [member for member in group.get('proxies', []) if member in group_names]
             for name, group in ((g['name'], g) for g in groups)}
    _cycle_names(graph, {name: group_fields[name] + '.proxies' for name in group_names})

    raw_subrules = data.get('sub-rules', {})
    raw_subrules = _mapping(raw_subrules, '$.sub-rules')
    if len(raw_subrules) > MAX_SUBRULES:
        _error('$.sub-rules', '子规则数量超过限制', 'limit')
    sub_rules = {}
    for name, rules in raw_subrules.items():
        _validate_name(name, '$.sub-rules.' + name)
        rules = _list(rules, '$.sub-rules.' + name)
        if not rules:
            _error('$.sub-rules.' + name, '子规则不能为空', 'rule')
        sub_rules[name] = copy.deepcopy(rules)
    sub_names = set(sub_rules)

    total_rules = 0
    for name, rules in sub_rules.items():
        total_rules += len(rules)
        for index, rule in enumerate(rules):
            _validate_rule(rule, '$.sub-rules.{}.{}'.format(name, index),
                           known_targets=known_targets, subrules=sub_names,
                           rule_providers=rule_providers, allow_geo=allow_geo)
    sub_graph = {}
    for name, rules in sub_rules.items():
        targets = []
        for rule in rules:
            kind, _, _, target = _parse_rule_text(rule, '$.sub-rules.' + name)
            if kind == 'SUB-RULE':
                targets.append(target)
        sub_graph[name] = targets
    _cycle_names(sub_graph, {name: '$.sub-rules.' + name for name in sub_names})

    raw_rules = data.get('rules')
    if raw_rules is None:
        rules = []
    else:
        rules = _list(raw_rules, '$.rules')
        if len(rules) > MAX_RULES:
            _error('$.rules', '规则数量超过限制', 'limit')
    if not rules and generated_default:
        rules = ['MATCH,' + groups[0]['name']]
    if not rules:
        _error('$.rules', '缺少规则', 'rule')
    total_rules += len(rules)
    if total_rules > MAX_RULES:
        _error('$.rules', '规则总数超过限制', 'limit')
    for index, rule in enumerate(rules):
        _validate_rule(rule, '$.rules[{}]'.format(index), known_targets=known_targets,
                       subrules=sub_names, rule_providers=rule_providers, allow_geo=allow_geo)
    last_kind, _, _, _ = _parse_rule_text(rules[-1], '$.rules[{}]'.format(len(rules) - 1))
    if last_kind not in ('MATCH', 'FINAL'):
        _error('$.rules[{}]'.format(len(rules) - 1), '最后一条规则必须是 MATCH 或 FINAL', 'rule')

    dns = _validate_dns(data['dns'], allow_geo=allow_geo) if 'dns' in data else None
    rule_kinds = {r.partition(',')[0].strip().upper()
                  for block in (rules, *sub_rules.values()) for r in block}
    # Mihomo can enable country filtering by default when a fallback is configured.
    country_dns = bool(dns and (dns.get('fallback-filter', {}).get('geoip', False)
                               or (dns.get('fallback') and dns.get('fallback-filter', {}).get('geoip', True))))
    hosts = _validate_hosts(data['hosts']) if 'hosts' in data else None
    generated_group = groups[0]['name'] if generated_default else None
    return ConfigModel(
        proxies=proxies, proxy_groups=groups, rules=copy.deepcopy(rules),
        sub_rules=sub_rules, proxy_providers=proxy_providers,
        rule_providers=rule_providers, dns=dns, hosts=hosts,
        generated_group=generated_group, needs_country='GEOIP' in rule_kinds or country_dns,
        needs_sites='GEOSITE' in rule_kinds or bool(dns and dns.get('fallback-filter', {}).get('geosite')))
