"""Windows-only policy compiler. No disk I/O or controller calls."""
import copy
import ipaddress
import ntpath
import re

import control as core

ORIGINAL = "RH_Original"
TARGET = "RH_Default_"
TAG = "__rh2_exit_"


def pin_localhost(text):
    """Pin the exact callback host in the in-memory config only."""
    existing=core.body(text,'hosts')
    # Preserve all other host entries. Refuse ambiguous overrides instead of
    # ever sending a login URL to a non-loopback address.
    for line in existing.splitlines():
        if re.match(r'''(?i)^\s*['"]?localhost\.?['"]?\s*:''',line):
            if not re.fullmatch(r'''(?i)\s*['"]?localhost['"]?\s*:\s*['"]?127\.0\.0\.1['"]?\s*''',line):
                raise ValueError('conflicting localhost mapping')
            return text
    indent=re.search(r'(?m)^( +)[^ #\n]',existing)
    return core.replace_block(text,'hosts',existing+(indent[1] if indent else '  ')+'localhost: 127.0.0.1\n')


CALLBACK_PORTS='80/443/1024-65535'


def excluded_ports(text,listener):
    ports=set()
    for key in ('mixed-port','port','socks-port','redir-port','tproxy-port'):
        match=re.search(r'(?m)^'+key+r'''[ \t]*:[ \t]*['"]?(\d+)['"]?[ \t]*$''',text)
        if match:
            ports.add(int(match[1]))
    for port in re.findall(r'''(?m)^external-controller(?:-tls)?:[^\n]*:(\d+)['"]?[ \t]*$''',text):
        ports.add(int(port))
    if listener:
        ports.add(listener['port'])
    return sorted(p for p in ports if p in (80,443) or 1024<=p<=65535)


def callback_rules(text,listener=None):
    # Require both the literal name and a loopback IP. A numeric address, a
    # suffix such as foo.localhost or a LAN hostname cannot opt into DIRECT.
    terms=['NETWORK,TCP','DOMAIN,localhost','IP-CIDR,127.0.0.1/32,no-resolve','DST-PORT,'+CALLBACK_PORTS]
    for port in excluded_ports(text,listener):
        terms.append('NOT,((DST-PORT,'+str(port)+'))')
    return ['AND,('+','.join('('+t+')' for t in terms)+'),DIRECT','DOMAIN,localhost,REJECT']


def callback_loaded(items,text,listener):
    if len(items)<2 or any((r.get('extra') or {}).get('disabled') for r in items[:2]):
        return False
    allow,stop=items[:2]
    checks=['(Network,tcp)','(Domain,localhost)','(IPCIDR,127.0.0.1/32)','(DstPort,'+CALLBACK_PORTS+')']
    checks.extend('(NOT,(!(DstPort,'+str(p)+')))' for p in excluded_ports(text,listener))
    return (allow.get('type')=='AND' and allow.get('proxy')=='DIRECT'
            and allow.get('payload')=='('+' && '.join(checks)+')'
            and stop.get('type')=='Domain' and stop.get('payload')=='localhost' and stop.get('proxy')=='REJECT')


def normalize(path):
    # Process paths are part of Mihomo's rule grammar, not shell arguments.
    path = ntpath.normpath(path)
    if (not re.fullmatch(r'[a-zA-Z]:\\[^,\x00-\x1f*?"<>|:]+\.exe', path, re.I)
            or path.count('(') != path.count(')') or ')(' in path):
        raise ValueError('unsupported executable')
    depth = 0
    for char in path:
        depth += (char == '(') - (char == ')')
        if depth < 0:
            raise ValueError('unbalanced path')
    return path


def rules(items, indent=''):
    return ''.join(indent + '- ' + core.quoted(item) + '\n' for item in items)


def check_front(name, db):
    # A group resolving to DIRECT would contact the residential server locally.
    seen = set()
    while name:
        if name in seen or not core.is_proxy(name, db):
            raise ValueError('unusable front')
        seen.add(name)
        item = db[name]
        if 'all' not in item:
            return
        name = item.get('now')
        if not name or name not in item['all']:
            raise ValueError('no selected front')


def clone_subrules(text):
    """Copy original sub-rules under private names before rewriting a subscription."""
    raw = core.body(text, 'sub-rules')
    names = {}
    branches = []
    for part in re.split(r'(?m)(?=^  [^\s-].*:\s*$)', raw):
        if not part.strip():
            continue
        key, _, entries = part.partition('\n')
        name = core.scalar(key.strip()[:-1])
        if not key.endswith(':') or name in names or ',' in name:
            raise ValueError('invalid sub-rule')
        names[name] = TARGET + str(len(names))
        branches.append((name, core.rule_list(entries)))

    def rename(rule):
        if rule.strip().upper().startswith('SUB-RULE,'):
            prefix, name = rule.rsplit(',', 1)
            if name not in names:
                raise ValueError('unknown sub-rule')
            return prefix + ',' + names[name]
        return rule

    copied = ''.join('  ' + names[k] + ':\n' + rules(map(rename, items), '  ')
                     for k, items in branches)
    original = list(map(rename, core.rule_list(core.body(text, 'rules'))))
    if not original or not original[-1].upper().startswith(('MATCH,', 'FINAL,')):
        raise ValueError('missing terminal rule')
    return copied + '  ' + ORIGINAL + ':\n' + rules(original, '  ')


def local_rules(networks):
    # Never turn an arbitrary route, VPN prefix or public destination into DIRECT.
    allowed = [ipaddress.ip_network(s) for s in
               ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','169.254.0.0/16',
                'fc00::/7','fe80::/10')]
    yield 'IP-CIDR,127.0.0.0/8,DIRECT,no-resolve'
    yield 'IP-CIDR6,::1/128,DIRECT,no-resolve'
    for text in sorted(set(networks)):
        net = ipaddress.ip_network(text, strict=False)
        if any(net.version == n.version and net.subnet_of(n) for n in allowed):
            kind = 'IP-CIDR6' if net.version == 6 else 'IP-CIDR'
            yield f'{kind},{net},DIRECT,no-resolve'


def compile_policy(base, db, node, mode, apps, networks=(), listener=None):
    if mode not in ('rule', 'global', 'off'):
        raise ValueError('invalid policy')
    if any(token in base for token in (ORIGINAL, TARGET, TAG)):
        raise ValueError('reserved name in subscription')
    prefix = []
    paths = set()
    if mode != 'off':
        if mode == 'global' or listener is not None:
            front = core.global_front(core.rule_list(core.body(base, 'rules')), db)
            check_front(front,db)
        result = core.wrap(base, db, node, mode, 'rule', listener)
        result = pin_localhost(result)
        prefix.extend(callback_rules(base,listener))
    for app in apps:
        path = normalize(app['path'])
        if path.lower() in paths:
            raise ValueError('duplicate application')
        paths.add(path.lower())
        if app['policy'] == 'residential':
            # Firefox uses a dedicated HTTP gateway for the chosen profile.
            # Never apply its restrictions to unrelated profiles sharing an EXE.
            if app.get('adapter') == 'firefox':
                if mode != 'off' and not listener:
                    raise ValueError('missing private inbound')
                continue
            if mode != 'off' and app.get('adapter') == 'process':
                if not listener:
                    raise ValueError('missing residential outbound')
                prefix.append('PROCESS-PATH,' + path + ',' + listener['proxy'])
            # Mihomo can skip non-UDP outbounds. Stop the same match here.
            prefix.append('PROCESS-PATH,' + path + ',REJECT')
        elif app['policy'] == 'original':
            if mode == 'off':
                continue
            prefix.append('SUB-RULE,(PROCESS-PATH,' + path + '),' + ORIGINAL)
            prefix.append('PROCESS-PATH,' + path + ',REJECT')
        else:
            raise ValueError('unknown application policy')
    if mode == 'off':
        if listener:
            raise ValueError('listener forbidden when off')
        if not prefix:
            return base
        result = base
    else:
        if any(app['policy'] == 'original' for app in apps):
            subs = core.body(result, 'sub-rules') + clone_subrules(base)
            result = core.replace_block(result, 'sub-rules', subs)
        if mode == 'global':
            prefix.extend(local_rules(networks))
    if any(a.get('adapter') != 'firefox' for a in apps):
        result, count = re.subn(r'(?m)^find-process-mode:.*$', 'find-process-mode: always', result)
        if not count:
            result += 'find-process-mode: always\n'
    if not prefix:
        return result
    return core.replace_block(result, 'rules', rules(prefix) + core.body(result, 'rules'))


def _valid_port(port):
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('invalid mixed port')
    return port


def deny_payload(mixed_port):
    """Ordinary ingress stays on loopback and rejects every request."""
    return {
        'mode': 'rule',
        'mixed-port': _valid_port(mixed_port),
        'bind-address': '127.0.0.1',
        'allow-lan': False,
        'ipv6': False,
        'geo-auto-update': False,
        'log-level': 'warning',
        'dns': {'enable': False},
        'tun': {'enable': False},
        'profile': {'store-selected': False, 'store-fake-ip': False},
        'rules': ['MATCH,REJECT'],
    }


def compile_subscription(model, mixed_port, *, deny_only=False):
    """Compile a normalized ConfigModel to a Mihomo memory payload.

    deny_only includes proxies/groups for a preflight readback but routes every
    ordinary request to REJECT.  No controller/listener/secret fields come from
    the subscription; the caller's CoreHost keeps owning those.
    """
    _valid_port(mixed_port)
    payload = deny_payload(mixed_port)
    payload['proxies'] = copy.deepcopy(list(model.proxies))
    payload['proxy-groups'] = copy.deepcopy(list(model.proxy_groups))
    if model.proxy_providers:
        payload['proxy-providers'] = copy.deepcopy(model.proxy_providers)
    if deny_only:
        # Preflight checks membership only. Do not start health probes while
        # evaluating an uncommitted source, even for automatic groups.
        for group in payload['proxy-groups']:
            group['type'] = 'select'
            for key in ('url', 'interval', 'strategy', 'expected-status', 'timeout',
                        'max-failed-times', 'lazy'):
                group.pop(key, None)
        payload['rules'] = ['MATCH,REJECT']
        return payload
    payload.update({'tcp-concurrent': True, 'unified-delay': True})
    payload['rules'] = copy.deepcopy(list(model.rules))
    if model.sub_rules:
        payload['sub-rules'] = copy.deepcopy(model.sub_rules)
    if model.rule_providers:
        payload['rule-providers'] = copy.deepcopy(model.rule_providers)
    if model.dns is not None:
        payload['dns'] = copy.deepcopy(model.dns)
    else:
        payload['dns'] = {'enable': False}
    if model.hosts is not None:
        payload['hosts'] = copy.deepcopy(model.hosts)
    return payload
