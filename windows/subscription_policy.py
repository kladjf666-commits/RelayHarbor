"""Ordinary proxy modes compiled as ordered Mihomo rules; core mode stays rule."""
import copy
import hashlib
import json

import routing

MODES = ('rule', 'global', 'direct')
_LOCAL_NETWORKS = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16')
MODE_LABELS = {'rule': '规则', 'global': '全局', 'direct': '直连'}


def derive_front(model, preferred=None, groups=None):
    """Resolve a concrete proxy node suitable as the global front."""
    if model is None:
        return ''
    proxies = list(model.proxy_names())
    if preferred:
        return preferred if preferred in proxies else ''
    if isinstance(groups, dict):
        for group in model.proxy_groups:
            if str(group.get('type', '')).lower() != 'select':
                continue
            item = groups.get(group['name'])
            if isinstance(item, dict) and item.get('now') in proxies:
                return item['now']
    return proxies[0] if proxies else ''


def policy_model(model, mode, front=None):
    """Return a model whose rules implement the selected ordinary mode.

    ConfigSession normalizes this copy and verifies the generated rules on
    readback. The core itself is always loaded with mode=rule.
    """
    if mode not in MODES:
        raise ValueError('invalid normal mode')
    if mode == 'rule':
        return model
    result = copy.copy(model)
    result.sub_rules = {}
    if mode == 'direct':
        result.rules = list(routing.local_rules(_LOCAL_NETWORKS)) + [
            'NETWORK,TCP,DIRECT', 'MATCH,REJECT']
        return result
    proxies = set(model.proxy_names())
    if not isinstance(front, str) or front not in proxies:
        raise ValueError('missing global front')
    rules = list(routing.local_rules(_LOCAL_NETWORKS))
    rules.append('NETWORK,TCP,' + front)
    rules.append('MATCH,REJECT')
    result.rules = rules
    return result


def rules_digest(rules):
    # Match counters change with every request even when the policy is unchanged.
    if isinstance(rules, list):
        rules = copy.deepcopy(rules)
        for rule in rules:
            extra = rule.get('extra') if isinstance(rule, dict) else None
            if isinstance(extra, dict):
                for name in ('hitCount', 'missCount', 'hitAt', 'missAt'):
                    extra.pop(name, None)
    try:
        raw = json.dumps(rules, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    except (TypeError, ValueError):
        raw = repr(rules)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()
