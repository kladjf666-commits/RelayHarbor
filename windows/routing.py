"""Windows-only policy compiler. No disk I/O or controller calls."""
import ipaddress
import ntpath
import re

import control as core

ORIGINAL = "RH_Original"
TARGET = "RH_Default_"
TAG = "__rh2_exit_"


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
