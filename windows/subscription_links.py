"""Bounded conversion of common subscription envelopes. No I/O or URL fetching."""
import base64
import binascii
import json
import re
from urllib.parse import parse_qsl, unquote, urlsplit

_SCHEME = re.compile(r'^([a-z][a-z0-9+.-]{0,23})://', re.I)
_BASE64 = re.compile(r'[A-Za-z0-9+/_-]+={0,2}')
_MAX_LINK = 16384


class FormatError(ValueError):
    """Messages must not contain supplied text, URLs, or parser exception details."""


def _require(condition):
    if not condition:
        raise ValueError()


def _b64(value):
    _require(_BASE64.fullmatch(value))
    raw = value.rstrip('=')
    return base64.b64decode(raw + '=' * (-len(raw) % 4), altchars=b'-_', validate=True).decode('utf-8-sig')


def _decode(value):
    _require(not re.search(r'%(?![a-fA-F0-9]{2})', value))
    result = unquote(value, errors='strict')
    _require(not re.search(r'[\x00-\x1f\x7f]', result))
    return result


def _flag(value):
    _require(value.lower() in ('1', '0', 'true', 'false'))
    return value.lower() in ('1', 'true')


def _transport(node, params):
    kind = node['type']
    network = params.pop('type', 'tcp') or 'tcp'
    _require(network in ('tcp', 'ws', 'grpc', 'h2'))
    _require(params.pop('headerType', 'none') in ('', 'none'))
    if network == 'ws':
        opts = {'path': params.pop('path', '/') or '/'}
        if params.get('host'):
            opts['headers'] = {'Host': params.pop('host')}
        node.update(network='ws', **{'ws-opts': opts})
    elif network == 'grpc':
        _require(params.pop('mode', '') in ('', 'gun'))
        node.update(network='grpc', **{'grpc-opts': {'grpc-service-name': params.pop('serviceName', '')}})
    elif network == 'h2':
        opts = {'path': params.pop('path', '/') or '/'}
        if params.get('host'):
            opts['host'] = params.pop('host').split(',')
        node.update(network='h2', **{'h2-opts': opts})
    security = params.pop('security', 'tls' if kind == 'trojan' else 'none')
    _require(security in ('', 'tls', 'none', 'reality'))
    if kind == 'trojan':
        _require(security == 'tls')
    elif security in ('tls', 'reality'):
        node['tls'] = True
    if security == 'reality':
        _require(kind == 'vless' and params.get('pbk') and params.get('sni'))
        node['reality-opts'] = {'public-key': params.pop('pbk'), 'short-id': params.pop('sid', '')}
        _require(params.pop('spx', '') in ('', '/'))
    if kind == 'vless':
        _require(params.pop('encryption', 'none') in ('', 'none'))
        if params.get('flow'):
            node['flow'] = params.pop('flow')


def _tls(node, params):
    if params.get('sni'):
        key = 'servername' if node['type'] in ('vmess', 'vless') else 'sni'
        node[key] = params.pop('sni')
    if params.get('alpn'):
        node['alpn'] = params.pop('alpn').split(',')
    if params.get('fp'):
        node['client-fingerprint'] = params.pop('fp')
    for key in ('allowInsecure', 'insecure', 'skip-cert-verify'):
        if key in params:
            _require(not _flag(params.pop(key)))


def _vmess(body):
    data = json.loads(_b64(body))
    _require(isinstance(data, dict))
    _require(not set(data) - set('v ps add port id aid scy net type host path tls sni alpn fp allowInsecure'.split()))
    _require(all(type(v) in (int, str) and not re.search(r'[\x00-\x1f\x7f]', str(v))
                 for v in data.values()))
    node = {'type':'vmess', 'server':data['add'], 'port':data['port'], 'uuid':data['id'],
            'alterId':int(data.get('aid') or 0), 'cipher':data.get('scy') or 'auto'}
    _require(isinstance(node['uuid'], str) and node['uuid'])
    params = {k:str(data[k]) for k in ('host','path','sni','alpn','fp','allowInsecure') if data.get(k)}
    params.update(type=data.get('net','tcp'), headerType=data.get('type','none'), security=data.get('tls',''))
    if params['type'] == 'grpc':
        params['serviceName'] = params.pop('path', '')
    _transport(node, params)
    _tls(node, params)
    _require(not any(params.values()))
    return node, data.get('ps', '')


def _link(line):
    _require(len(line) <= _MAX_LINK and not re.search(r'[\x00-\x1f\x7f]', line))
    scheme, body = line.split('://', 1)
    kind = scheme.lower()
    body, _, label = body.partition('#')
    label = _decode(label).strip()
    if kind == 'vmess':
        node, alias = _vmess(body)
        return node, label or alias
    if kind == 'hy2':
        kind = 'hysteria2'
    _require(kind in ('ss','vless','trojan','hysteria2'))
    authority, _, query = body.partition('?')
    params = {}
    # Python 3.9's strict parser treats an absent query as a malformed field.
    fields = parse_qsl(query, keep_blank_values=True, strict_parsing=True,
                       max_num_fields=48, errors='strict') if query else ()
    for key, value in fields:
        _require(key and key not in params and not re.search(r'[\x00-\x1f\x7f]', value))
        params[key] = value
    if kind == 'ss' and '@' not in authority:
        authority = _b64(authority)
        _require(not re.search(r'[\x00-\x1f\x7f]', authority))
    auth, sep, endpoint = authority.rpartition('@')
    _require(sep and auth and endpoint)
    address = urlsplit('//' + endpoint)
    _require(address.hostname and address.port and address.path in ('', '/') and not address.fragment
             and not address.query and not address.username)
    node = {'type':kind, 'server':address.hostname, 'port':address.port}
    auth = _decode(auth)
    if kind == 'ss':
        if ':' not in auth:
            auth = _b64(auth)
            _require(not re.search(r'[\x00-\x1f\x7f]', auth))
        cipher, _, password = auth.partition(':')
        _require(cipher and password)
        node.update(cipher=cipher, password=password)
    else:
        node['uuid' if kind == 'vless' else 'password'] = auth
        if kind == 'hysteria2':
            if params.get('obfs'):
                _require(params['obfs'] == 'salamander' and params.get('obfs-password'))
                node['obfs'] = params.pop('obfs')
                node['obfs-password'] = params.pop('obfs-password')
        else:
            _transport(node, params)
        _tls(node, params)
    if 'udp' in params:
        node['udp'] = _flag(params.pop('udp'))
    _require(not any(params.values()))
    return node, label


def unpack(text, max_proxies):
    """Return YAML text or a proxy list. Decode at most one outer Base64 layer."""
    source = text.strip()
    if len(source) >= 12 and source.isascii() and ':' not in source:
        token = ''.join(source.split())
        if _BASE64.fullmatch(token):
            try:
                decoded = _b64(token).strip()
            except (ValueError, binascii.Error):
                decoded = ''
            if decoded and (':' in decoded or decoded.startswith(('<', '[', '{'))):
                source = text = decoded
    if source.startswith('<'):
        raise FormatError('订阅地址返回的是网页，请检查登录、验证或订阅有效期，并复制 Clash / Mihomo 订阅地址。')
    if not source:
        raise FormatError('订阅内容为空，请检查订阅有效期和地址。')
    if not _SCHEME.match(source):
        return text
    nodes = []
    used = set()
    suffix = {}
    for index, line in enumerate(source.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if len(nodes) >= max_proxies:
            raise FormatError('节点数量超过限制。')
        try:
            node, name = _link(line)
            base = (name or '{} {:02d}'.format(node['type'].upper(), index)).strip().replace(',', '，')
            name = base
            while name in used:
                suffix[base] = suffix.get(base, 1) + 1
                name = '{} ({})'.format(base, suffix[base])
            used.add(name)
            node['name'] = name
            nodes.append(node)
        except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError, binascii.Error):
            raise FormatError('第 {} 行节点链接无效或参数暂不支持，请改用 Clash / Mihomo 格式订阅。'.format(index)) from None
    return nodes
