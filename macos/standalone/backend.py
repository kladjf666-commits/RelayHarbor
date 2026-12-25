"""Private JSON-lines interface for the native macOS client."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import stat
import sys
import threading
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if (HERE / 'engine').is_dir():
    sys.path[:0] = [str(HERE), str(HERE / 'engine')]
else:
    sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'windows'),
                    str(HERE.parents[1] / 'shared')]

import config_model
import residential_policy
from catalog import Catalog
import core_api
import dashboard
import browser
import bridge
import automation
import app_updates
import time
import diagnostics
import recovery
from network import Network
from ingress import AppGate, MacPolicy, application, scope
import subscription_fetch
import subscriptions
from core import DarwinAPI, Core, CoreError, VERSION


# Only an explicit --tun-lab build changes this constant in the staged copy.
TUN_LAB = False
CHECK_URL = 'https://cp.cloudflare.com/generate_204'


def private_directory(path):
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or
            stat.S_IMODE(info.st_mode) != 0o700):
        raise CoreError('数据目录须由当前用户独占。')


def subscription_model(data):
    parsed = config_model.subscription_sections(config_model.parse_source(data))
    return normalize_model(parsed)


def normalize_model(parsed):
    model = config_model.normalize(parsed, allow_geo=True)
    for branch in (model.rules, *model.sub_rules.values()):
        if any(re.search(r'(?:^|\()\s*PROCESS-(?:PATH|NAME)(?:-REGEX)?\s*,', rule, re.I)
               for rule in branch):
            raise config_model.ConfigError('本机代理无法可靠识别应用进程，不能载入进程分流规则。')
    return model


class Client:
    def __init__(self, core, cancel, store, *, network_enabled=False):
        self.network = Network(core, cancel, enabled=network_enabled, tun_enabled=TUN_LAB)
        self.network.attach = self._restart_core
        self.timings = None
        self.core = core
        self.cancel = cancel
        self.store = store
        self.geo_files = []
        for name, pin in subscriptions._GEO_FILES.items():
            path = core.geo_directory / name
            try:
                if (not path.is_symlink() and path.is_file() and path.stat().st_size <= 32 << 20
                        and hashlib.sha256(path.read_bytes()).hexdigest() == pin):
                    self.geo_files.append(name)
            except OSError:
                continue
        self.catalog, self.active, stored = store.load(normalize_model)
        # Older catalogs could store two different fixed nodes. Preserve those
        # choices until an explicit selection unifies them for this subscription.
        for record in self.catalog.values():
            previous = record.get('residentialFront')
            if previous and record.setdefault('front', previous) == previous:
                record.pop('residentialFront')
        try:
            bridge.verify_binary()
            self.xray = bridge.VERSION
        except CoreError:
            self.xray = ''
        self.gate = None
        self.preview = None
        self.browser = browser.Browser(stored.get('firefox'))
        self.settings = {'apps': [], 'normal': 'rule', 'residential': None, 'enabled': False, 'mode': 'rule', **stored}
        self.session = None
        self.home_check = {}
        self.live = {}
        self.probe_evidence = None
        self.delays = []
        self.delay_core = None
        self.checked_leaves = {}
        self.traffic = dashboard.Traffic()
        self.dashboard_results = {}
        self.log = diagnostics.Timeline(store.root)
        self.updates = app_updates.Updates(store.root, store.test_key is None)
        self.automation = automation.Automation(self)
        self.network.before_takeover = self.automation.seal_opening
        self.diagnosis = {}
        self.report = ''
        self.migration = None
        self.automation.after()

    @property
    def profile(self):
        return self.catalog.get(self.active)

    def disconnect(self):
        self.updates.cancel(proxy_only=True)
        self.automation.invalidate()
        self.automation.clear_ip()
        self.diagnosis = {}
        self.network.close()
        self.browser.revoke()
        gate, self.gate = self.gate, None
        try:
            if gate:
                gate.close()
        finally:
            if self.session and self.session.confirmed_policy:
                self.session.confirmed_policy.close()
            self.core.stop()
            self.session = None
        self.home_check = {}
        self.live = {}
        self.probe_evidence = None
        self.dashboard_results = {}
        self.traffic = dashboard.Traffic()

    def _check_cancel(self):
        if self.cancel.is_set():
            raise CoreError('操作已取消。')

    def _takeover_options(self, request):
        return dict(stack=request.get('tunStack', 0), mtu=request.get('tunMTU', 1400),
                    dns=request.get('tunDNS', False))

    def _restart_core(self, port, tun=None):
        # An unmodified Mihomo can inherit a new utun only at process start.
        if self.session and self.session.confirmed_policy:
            self.session.confirmed_policy.close()
        self.session = None
        self.core.stop()
        self.core.start(port, tun=tun, lease=self.network.proxy_socket if tun else None)
        self.session = subscriptions.ConfigSession(self.core, self.core.api)
        self.live = self._apply(self.profile)
        self._arm()

    def _switch_takeover(self, request):
        if not self.session:
            raise CoreError('请先连接。')
        net = self.network
        old, target = net.mode, request.get('takeover')
        if target == old:
            return
        protected = bool(self.settings['apps'] or self.browser.record)
        options = self._takeover_options(request)
        if target == 'tun' and not TUN_LAB:
            raise CoreError('此构建未开放 TUN。')
        net.validate(target, protected, **options)
        previous = (dict(stack=net.stack, mtu=net.mtu, dns=bool(self.core.tun_dns_servers))
                    if old == 'tun' else {})
        port = self.gate.port if self.gate else self.core.port

        def activate(mode, parameters):
            if net.warning or net.journal.exists():
                raise CoreError(net.warning or '系统代理未恢复。')
            self._check_cancel()
            net.prepare(mode, protected, **parameters)
            if mode != 'tun' and not self.core.running:
                self._restart_core(port)
            if mode != 'local':
                net.confirm(mode, port)
            self._check_cancel()

        self._check_cancel()
        self.automation.invalidate()
        self.automation.cache.clear()
        self.automation.home = None
        self.automation.retry = 0
        self.home_check, self.dashboard_results, self.delays = {}, {}, []
        self.traffic = dashboard.Traffic()
        self.probe_evidence = None
        net.close()
        try:
            activate(target, options)
        except Exception as error:
            try:
                net.close()
                if old != 'local' and not net.status()['helperReady']:
                    raise CoreError('原接管会话已结束。')
                activate(old, previous)
            except Exception:
                self.disconnect()
                raise CoreError(net.warning or '切换未完成，无法确认原接管方式，已断开。') from error
            reason = str(error) if isinstance(error, CoreError) else '新方式未通过核验。'
            raise CoreError(reason + ' 已恢复原接管方式。') from error

    def _policy(self, profile, settings, owner):
        home = settings['residential']
        if owner.tun and home:
            # TUN always uses Mihomo's native dialer-proxy. Preserve the saved
            # HTTP engine preference for manual and system proxy sessions.
            home = dict(home, engine='mihomo')
        return MacPolicy(
            profile['model'], port=owner.port,
            own_ports=(owner.control_port, self.gate.port if self.gate else None),
            browser=bool(self.browser.record), branches=[row['policy'] for row in settings['apps']],
            normal_mode=settings['normal'], normal_front=profile.get('front', ''),
            follow_selection=bool(profile.get('front') and not profile.get('residentialFront')),
            residential_enabled=settings['enabled'], residential_mode=settings['mode'],
            residential_front=profile.get('residentialFront', profile.get('front', '')), profile=home)

    def _apply(self, profile, settings=None):
        settings = self.settings if settings is None else settings
        model = profile['model']
        self.browser.revoke()
        if self.gate:
            self.gate.revoke()
        policy = self._policy(profile, settings, self.core)

        def verify(result):
            self._check_cancel()
            self.core.verify_settings()
            policy.verify_ports(self.core)
            policy.validate_live_chain(model, result.groups, self.core.api.proxies())

        session = self.session
        preflight = session.preflight(model, selections=profile['choices'], policy=policy)
        try:
            self._close_connections()
            self._check_cancel()
            previous = session.confirmed_policy
            groups = session.commit(model, preflight, verify=verify).groups
        except Exception:
            policy.close()
            if self.session:
                session.discard()
            raise

        if previous:
            previous.close()
        return groups

    def _arm(self):
        if not self.session:
            return
        try:
            self.browser.arm(self.core, self.session.confirmed_policy)
            if self.gate:
                self.gate.arm(self.session.confirmed_policy)
        except Exception:
            self.disconnect()
            raise CoreError('应用或 Firefox 入口无法核验，已断开连接。') from None

    def _restore_current(self):
        self.probe_evidence = None
        try:
            current = self.profile
            self.live = self.core.verify_runtime(current['model'], current['choices'],
                                                 self.session.confirmed_policy)
            self._arm()
        except Exception:
            self.disconnect()
            raise CoreError('无法确认上次配置，已关闭代理入口。') from None

    def _publish(self, records, active, settings=None, *, preserve_check=False):
        settings = self.settings if settings is None else settings
        self.store.save(records, active, settings)
        self.catalog, self.active, self.settings = records, active, settings
        if not preserve_check:
            self.home_check = {}

    def _activate(self, identifier, candidate, settings=None):
        if (settings or self.settings)['enabled'] and not candidate.get('front'):
            raise CoreError('住宅需要固定节点。请关闭住宅后选择新节点。')
        next_live = {}
        records = dict(self.catalog, **{identifier: candidate})
        if self.session is not None:
            try:
                next_live = self._timed('policyMs', self._apply, candidate, settings)
            except Exception:
                self._restore_current()
                raise
        try:
            self._publish(records, identifier, settings)
        except CoreError:
            if self.session is not None:
                try:
                    self.live = self._apply(self.profile)
                    self._arm()
                except Exception:
                    self.disconnect()
                    raise CoreError('存档失败且无法恢复旧订阅，代理入口已关闭。') from None
            raise
        self.live = next_live
        self._arm()
        self.delays = []
        self.dashboard_results = {}
        self.traffic = dashboard.Traffic()
        self.probe_evidence = None

    def import_source(self, source, kind, refresh_id=None):
        if kind not in ('local', 'https') or not isinstance(source, str) or not source:
            raise CoreError('请选择本地订阅或填写 HTTPS 地址。')
        if kind == 'local':
            source = str(Path(source).expanduser().resolve(strict=True))
            snapshot = subscriptions.read_snapshot(source)
            title, usage, data = Path(source).name, None, snapshot.data
        else:
            fetched = subscription_fetch.SubscriptionFetcher().fetch(source)
            title, usage, data = fetched.title or 'HTTPS 订阅', fetched.usage, fetched.data
        self._check_cancel()
        model = subscription_model(data)
        identifier = hashlib.sha256((kind + '\0' + source).encode()).hexdigest()
        if refresh_id is not None and identifier != refresh_id:
            raise CoreError('订阅来源发生变化，请重新导入。')
        old = self.catalog.get(identifier)
        choices = {
            group['name']: chosen for group in model.proxy_groups
            if group['type'] == 'select'
            and (chosen := (old or {}).get('choices', {}).get(group['name']))
            in model.expected_group_members(group)
        }
        candidate = {'source': source, 'kind': kind, 'title': title, 'usage': usage,
                     'model': model, 'choices': choices, 'updated': time.time(),
                     'favorites': [n for n in (old or {}).get('favorites', []) if n in model.proxy_names()]}
        if (old or {}).get('picked') in model.groups():
            candidate['picked'] = old['picked']
        if old and old.get('alias'):
            candidate['alias'] = old['alias']
        for field in ('front', 'residentialFront'):
            selection = (old or {}).get(field)
            if selection in model.proxy_names():
                candidate[field] = selection
        if candidate.get('front') and old.get('autoFront'):
            candidate['autoFront'] = True
            if old.get('autoGroup') and choices.get(old['autoGroup']) == candidate['front']:
                candidate['autoGroup'] = old['autoGroup']
        if old and old.get('front') and not candidate.get('front') and (
                self.settings['enabled'] or self.settings['normal'] == 'global'):
            raise CoreError('刷新后固定节点已失效，保留原订阅。')
        if old and identifier != self.active:
            self._publish(dict(self.catalog, **{identifier: candidate}), self.active)
        else:
            self._activate(identifier, candidate)

    def _close_connections(self):
        connections = self.core.api.connections()
        previous = {item['id'] for item in connections.get('connections') or []}
        if previous:
            self.core.api.close_all()
        if previous and any(item['id'] in previous for item in self.core.api.connections().get('connections') or []):
            self.disconnect()
            raise CoreError('旧连接未能关闭，已停止代理。')

    def _select(self, group, node, *, automatic=False):
        profile = self.profile
        definition = profile['model'].groups().get(group)
        if (definition is None or definition['type'] != 'select' or
                node not in profile['model'].expected_group_members(definition)):
            raise CoreError('请选择手动策略组内的节点。')
        previous = dict(profile['choices'])
        updated = dict(previous, **{group: node})
        candidate = dict(profile, choices=updated)
        candidate['picked'] = group
        candidate['autoFront'] = automatic
        if automatic:
            candidate['autoGroup'] = group
        else:
            candidate.pop('autoGroup', None)
        if node in profile['model'].proxy_names():
            candidate['front'] = node
            candidate.pop('residentialFront', None)
        elif self.settings['enabled']:
            raise CoreError('住宅线路需要具体的前置节点。')
        if self.settings['enabled'] or self.settings['normal'] == 'global' or self.gate:
            self._activate(self.active, candidate)
            return
        records = dict(self.catalog, **{self.active: candidate})
        policy = self.session.confirmed_policy if self.session else None
        if self.session is not None:
            # _handle verified this exact snapshot before dispatching select.
            old = self.live[group]['now']
            try:
                self.core.api.select(group, node)
                self._close_connections()
                self._check_cancel()
                self.live = self.core.verify_runtime(profile['model'], updated, policy)
                self._publish(records, self.active)
            except Exception:
                try:
                    self.core.api.select(group, old)
                    self._close_connections()
                    self.live = self.core.verify_runtime(profile['model'], dict(previous, **{group: old}), policy)
                except Exception:
                    self.disconnect()
                    raise CoreError('无法确认旧节点，已关闭代理入口。') from None
                raise
        else:
            self._publish(records, self.active)
        self.probe_evidence = None
        self.delays = []
        self.dashboard_results = {}
        self.traffic = dashboard.Traffic()

    def preferences(self, request, *, automatic=False):
        action = request['action']
        settings = dict(self.settings)
        profile = None if self.profile is None else dict(self.profile)
        if action == 'front' or (action in ('normal', 'residential') and 'node' in request):
            if profile is None or request.get('node') not in profile['model'].proxy_names():
                raise CoreError('请选择当前订阅中的节点。')
            profile['front'] = request['node']
            profile['autoFront'] = automatic
            profile.pop('autoGroup', None)
            profile.pop('residentialFront', None)
        if action == 'normal':
            mode = request.get('mode')
            if mode not in ('rule', 'global', 'direct') or settings['enabled']:
                raise CoreError('请先关闭住宅代理，再更改普通代理模式。')
            if mode == 'global' and (profile is None or not profile.get('front')):
                raise CoreError('请在「节点」选择固定节点。')
            settings['normal'] = mode
        elif action == 'residential':
            enabled = request.get('enabled')
            mode = request.get('mode')
            if type(enabled) is not bool or mode not in ('rule', 'global'):
                raise CoreError('请选择有效的住宅模式。')
            if enabled:
                if profile is None or settings['residential'] is None:
                    raise CoreError('请先导入订阅并保存住宅配置。')
                if not settings['enabled'] or mode == 'global':
                    if profile.get('residentialFront') and not settings['enabled']:
                        raise CoreError('旧版保存了不同节点，请到「节点」选定一个共用的固定节点。')
                    if not profile.get('residentialFront', profile.get('front')):
                        raise CoreError('全局模式和「仅住宅 IP」应用需要在「节点」选择固定节点。')
            if enabled or settings['enabled']:
                # Old catalogs could have a different ordinary fixed node.
                # Turning off must remain possible if the node disappeared.
                settings['normal'] = 'rule' if not enabled and mode == 'global' and (
                    not profile or not profile.get('front')) else mode
            settings.update(enabled=enabled, mode=mode)
        elif action == 'residential-profile':
            if settings['enabled']:
                raise CoreError('请先关闭住宅代理。')
            settings['residential'] = residential_policy.normalize_profile(
                request.get('profile'), settings['residential'])
            if settings['residential'].get('engine') == 'xray' and not self.xray:
                raise CoreError('此应用包没有已校验的 Xray。')
        if profile is None:
            self._publish(self.catalog, self.active, settings)
            return
        self._activate(self.active, profile, settings)

    def check_residential(self, group):
        profile = self.profile
        enabled = self.settings['enabled']
        mode = self.settings['mode' if enabled else 'normal']
        if not profile or not self.settings['residential'] or mode == 'direct':
            raise CoreError('请先配置住宅代理，并在首页选择规则或全局模式。')
        strict = self.browser.record or any(row['policy'] == 'residential' for row in self.settings['apps'])
        infer_front = not enabled and not profile.get('front')
        if not enabled and profile.get('residentialFront'):
            raise CoreError('请到「节点」选定共用的固定节点。')
        self.home_check = {}
        model = profile['model']
        candidate = dict(self.settings, enabled=True, mode=mode, normal=mode)
        native = bool(self.core.tun)
        owner = self.core
        if not native:
            owner = self.delay_core = Core(self.core.root, self.core.binary, self.core.digest, self.core.socket_tool)
        policy = None
        restore = False
        try:
            if native and enabled:
                policy = self.session.confirmed_policy
                groups = self.live
            else:
                if native:
                    # Add controller-only test outbounds to the current rules.
                    # No traffic is assigned to the candidate before it passes.
                    payload = self.session.previous_payload
                else:
                    owner.start()
                    self._check_cancel()
                    session = subscriptions.ConfigSession(owner, owner.api)
                    payload = session.preflight(model, delay_only=infer_front).payload
                if infer_front:
                    node = self.automation.initial_front(owner, model.proxy_names(), CHECK_URL)
                    profile = dict(profile, front=node)
                self._check_cancel()
                policy = self._policy(profile, candidate, owner)
                policy.isolated_check = not native and policy.follow_selection and policy.profile['type'] == 'http'
                compiled = policy.compile(model)
                for key in ('proxies', 'dns', 'hosts', 'tcp-concurrent', 'unified-delay', 'ipv6'):
                    if key in compiled:
                        payload[key] = compiled[key]
                payload['proxy-groups'].append({'name': 'GLOBAL', 'type': 'select', 'proxies': ['REJECT']})
                listener = policy.xray or policy.check_listener
                if listener:
                    payload['listeners'] = [listener.listener()]
                if policy.xray:
                    policy.before_load(owner)
                restore = native
                owner.api.load_config(payload)
                owner.verify_settings()
                if native:
                    self.session.confirmed_policy.verify(model, owner.api.rules())
                else:
                    subscriptions._verify_deny(owner.api.rules())
                choices = dict(profile['choices'])
                for name, definition in model.groups().items():
                    now = self.live.get(name, {}).get('now')
                    if now and (not native or definition['type'] == 'select'):
                        choices[name] = now
                groups = owner.api.groups()
                for name, node in choices.items():
                    self._check_cancel()
                    if groups.get(name, {}).get('now') != node:
                        owner.api.select(name, node)
                if choices:
                    groups = owner.api.groups()
                subscriptions._verify_groups(model, groups, choices)
            policy.validate_live_chain(model, groups, owner.api.proxies())
            listener = policy.xray or policy.check_listener
            chains = {front: name for name, front in policy.atlas_dialers().items()}
            if not chains:
                raise CoreError('当前规则没有使用代理的线路。请切换到全局模式后再检测。')
            # Include the catch-all route even when the UI shows a different group.
            targets = [group] if group in chains else []
            for rule in model.rules:
                meta = config_model.rule_metadata(rule)
                if meta['kind'] in ('MATCH', 'FINAL') and meta['target'] in chains:
                    targets.append(meta['target'])
            if not targets:
                targets.append(next(iter(chains)))
            if strict:
                targets.append(policy.residential_front)
            tested = []
            leaves = {}
            for front in dict.fromkeys(targets):
                self._check_cancel()
                leaf = policy._resolve_live_group(front, groups, set(), model)
                leaves[front] = leaf
                label = front if leaf == front else f'{front} → {leaf}'
                try:
                    owner.api.delay(chains[front], CHECK_URL, timeout_ms=6500)
                except core_api.ControllerError:
                    self._check_cancel()
                    try:
                        owner.api.delay(leaf, CHECK_URL, timeout_ms=5000)
                    except core_api.ControllerError:
                        self._check_cancel()
                        self.home_check = dict(result='node', path=label)
                        raise CoreError('普通节点也无法访问检测站点。请先切换节点或检查网络。') from None
                    self.home_check = dict(result='residential', path=label)
                    if listener:
                        code = dashboard.home_status(owner, listener, policy.profile, urlsplit(CHECK_URL).hostname)
                        self.log.emit('residential.check', phase='CONNECT', http=code)
                        if code == 407:
                            raise CoreError('节点可用，住宅代理拒绝认证（HTTP 407）。请核对账号、密码和服务商授权。') from None
                    raise CoreError('节点可用，经过住宅代理访问失败。请核对协议、地址、端口和账号密码。') from None
                tested.append(label)
        finally:
            if not native:
                if policy:
                    policy.close()
                owner.stop()
                self.delay_core = None
            elif restore:
                try:
                    owner.api.load_config(self.session.previous_payload)
                    self.session._select(model, profile['choices'])
                    self._restore_current()
                except Exception:
                    self.disconnect()
                    raise CoreError('住宅检测后无法核验原配置，已断开。') from None
        self._check_cancel()
        if not enabled:
            request = dict(action='residential', enabled=True, mode=mode)
            if infer_front:
                request['node'] = profile['front']
            self.preferences(request, automatic=infer_front)
        self.checked_leaves = leaves
        self.home_check = dict(result='passed', path='、'.join(tested))

    def measure(self, group, node, url, batch, requested=None):
        self.delays = []
        if self.profile is None or not isinstance(url, str) or len(url) > 2048:
            raise CoreError('请选择节点并填写测速地址。')
        model = self.profile['model']
        definition = model.groups().get(group)
        known = set(model.proxy_names())
        if requested is not None and (not isinstance(requested, list) or not requested or
                                      any(n not in known for n in requested)):
            raise CoreError('请选择可测速的前置节点。')
        if requested is None and (definition is None or (not batch and node not in model.expected_group_members(definition))):
            raise CoreError('测速节点不属于当前策略组。')
        if url.startswith('https://'):
            subscription_fetch.validate_https_url(url)
        else:
            target = urlsplit(url)
            if (target.scheme != 'http' or not target.port or
                    target.netloc != f'127.0.0.1:{target.port}' or target.fragment or
                    target.port in (self.core.port, self.core.control_port, self.gate.port if self.gate else None)):
                raise CoreError('测速地址须使用 HTTPS 或本机回环 HTTP。')
        if requested is not None:
            members = requested
        elif self.session:
            members = self.live[group]['all']
        else:
            members = model.expected_group_members(definition)
        nodes = list(dict.fromkeys(n for n in members if n in known and (batch or n == node)))
        if not nodes:
            raise CoreError('请选择策略组内的实际代理节点。')
        chain = self.automation.chain() if requested is not None else None
        self.automation.start_speed(nodes, url, (chain, CHECK_URL) if chain else None)

    def cancel_operation(self):
        self.cancel.set()
        for owner in (self.core, self.delay_core):
            api = getattr(owner, 'api', None)
            if api is not None:
                api.cancel()

    def state(self):
        profile = self.profile
        groups = []
        if self.session and self.home_check.get('result') == 'passed':
            # A live automatic group can change without a UI selection.
            policy = self.session.confirmed_policy
            if any(policy._resolve_live_group(front, self.live, set(), profile['model']) != leaf
                   for front, leaf in self.checked_leaves.items()):
                self.home_check = {}
        if profile:
            model = profile['model']
            for group in model.proxy_groups:
                name = group['name']
                live = self.live.get(name, {})
                members = live.get('all', model.expected_group_members(group))
                now = live.get('now', profile['choices'].get(name, ''))
                if not now and group['type'] == 'select' and members:
                    now = members[0]
                groups.append({'name': name, 'members': members, 'now': now, 'manual': group['type'] == 'select'})
        return {**self.automation.view(), 'updates': self.updates.view(), 'diagnosis': self.diagnosis, 'report': self.report,
                'logIssue': self.log.issue, 'canUndo': (self.store.root / 'migration.sealed').is_file(),
                'favorites': (profile or {}).get('favorites', []), 'picked': (profile or {}).get('picked'),
                **self.network.status(), 'tunLab': TUN_LAB, 'tunDevice': self.network.tunnel,
                'connected': self.session is not None and self.core.running,
                'port': self.gate.port if self.gate else self.core.port,
                'firefox': self.browser.state(), 'preview': self.preview,
                'apps': self.settings['apps'], 'gateReason': self.gate.reason if self.gate else '',
                'xray': self.xray, 'geoFiles': self.geo_files, 'version': VERSION, 'architecture': os.uname().machine,
                'coreAvailable': self.core.binary.is_file(), 'groups': groups,
                'active': self.active, 'probe': self.probe_evidence, 'delay': self.delays[0] if len(self.delays) == 1 else None,
                'delays': self.delays,
                'normal': self.settings['normal'], 'residentialMode': self.settings['mode'],
                'residentialEnabled': self.settings['enabled'], 'residentialCheck': self.home_check,
                'residential': residential_policy.profile_public(self.settings['residential']),
                'autoFront': (profile or {}).get('autoFront', False), 'autoGroup': (profile or {}).get('autoGroup'),
                'front': (profile or {}).get('front'), 'legacyFront': (profile or {}).get('residentialFront'),
                'proxies': profile['model'].proxy_names() if profile else [],
                'dashboard': self.dashboard_results, 'flows': self.traffic.flows,
                'traffic': [[down, up] for _, down, up in self.traffic.samples],
                'subscriptions': [{'id': identifier, 'title': record.get('alias') or record['title'],
                                   'kind': record['kind'], 'updated': record.get('updated'), 'usage': record.get('usage')}
                                  for identifier, record in self.catalog.items()]}

    def _timed(self, phase, operation, *args, **kwargs):
        if self.timings is None:
            return operation(*args, **kwargs)
        started = time.monotonic()
        try:
            return operation(*args, **kwargs)
        finally:
            self.timings[phase] = round((time.monotonic() - started) * 1000)

    def handle(self, request):
        action = request.get('action')
        started = time.monotonic()
        self.timings = {} if action in ('connect', 'select', 'front', 'switch-takeover') else None
        success = False
        opening = action == 'connect' and not self.session and self.profile and self.automation.options['updates']
        if opening:
            self.updates.begin()
        before = self.automation.before(action)
        try:
            self._handle(request)
            success = True
            self.automation.seal_opening()
            if opening and self.session:
                self.updates.begin(self.core, paired=True)
            elif action == 'switch-takeover' and self.session and self.automation.options['updates']:
                self.updates.begin(self.core)
        except Exception as exc:
            self.log.emit('error', action=action, error=type(exc).__name__,
                          code=getattr(exc, 'code', None))
            raise
        finally:
            self.automation.after(before)
            if self.timings is not None:
                self.log.emit('route.timing', action=action, success=success, takeover=self.network.mode,
                              elapsedMs=round((time.monotonic() - started) * 1000), **self.timings)
                self.timings = None

    def _handle(self, request):
        action = request.get('action')
        if self.session is not None:
            current = self.profile
            try:
                self.live = self.core.verify_runtime(current['model'], current['choices'],
                                                     self.session.confirmed_policy)
                self.session.confirmed_policy.verify_ports(self.core)
            except Exception:
                self.disconnect()
                if action != 'disconnect':
                    raise CoreError('内核已退出或运行状态无法确认，代理入口已关闭。') from None
        if self.session and action != 'disconnect':
            try:
                self.network.check()
            except Exception:
                self.disconnect()
                raise
        if action == 'check-updates':
            if not self.updates.jobs:
                self.updates.begin(self.core if self.session else None)
            return
        if action == 'repair':
            if self.session:
                raise CoreError('修复前请断开连接。')
            self.network.repair()
            return
        if action == 'confirm':
            if not self.session:
                raise CoreError('请先启动本机端口。')
            try:
                self.network.confirm(request.get('takeover'), self.gate.port if self.gate else self.core.port)
            except Exception:
                self.disconnect()
                raise
            return
        if action == 'status':
            if self.session is not None:
                if self.browser.record and not self.browser.state()['valid']:
                    self.browser.revoke()
                    raise CoreError('Firefox 个人配置已变化，已撤销专用入口授权。')
                try:
                    self.traffic.update(self.core, self.profile, self.session.confirmed_policy)
                except core_api.ControllerError:
                    self.traffic = dashboard.Traffic()
            self.updates.tick(self.core if self.session else None, self.automation.options['updates'])
            self.automation.tick(request.get('visible', True), request.get('group', ''),
                                 request.get('networkChanged') is True, request.get('allNodes') is True)
            return
        if action == 'automation':
            self.automation.configure(request.get('options'))
            if not self.automation.options['updates']:
                self.updates.cancel()
        elif action == 'favorite':
            node = request.get('node')
            if not self.profile or node not in self.profile['model'].proxy_names():
                raise CoreError('请选择具体节点。')
            names = list(self.profile.get('favorites', []))
            if node in names:
                names.remove(node)
            else:
                names.append(node)
            self._publish({**self.catalog, self.active: dict(self.profile, favorites=names)}, self.active, preserve_check=True)
        elif action == 'diagnose':
            if not self.session:
                raise CoreError('请先连接。')
            key = request.get('key')
            if key == 'six':
                targets = {**dashboard.SITES, **diagnostics.CONTROLS}
                with ThreadPoolExecutor(max_workers=6) as pool:
                    rows = dict(zip(targets, pool.map(lambda host: dashboard.diagnose(
                        self.core, 'http', 'https://' + host + '/', self.log), targets.values())))
            elif key in ('http', 'ws'):
                rows = {key: dashboard.diagnose(self.core, key, request.get('url'), self.log)}
            else:
                raise CoreError('未知诊断方式。')
            self._check_cancel()
            self.diagnosis.update(rows)
        elif action == 'export':
            self.report = str(self.log.directory / self.log.export())
        elif action in ('measure-all', 'quick-speed'):
            if not self.profile:
                raise CoreError('请先导入订阅。')
            names = self.profile['model'].proxy_names() if action == 'measure-all' else request.get('nodes', [])
            self.measure(None, None, request.get('url', CHECK_URL), True, list(names))
        elif action == 'measure-home':
            chain = self.automation.chain()
            if not chain:
                raise CoreError('请先连接并启用住宅。')
            self.automation.start_speed([], CHECK_URL, (chain, CHECK_URL))
        elif action == 'cancel-speed':
            self.automation.cancel_speed()
        elif action in ('legacy-apply', 'legacy-undo'):
            if self.session or self.settings['enabled'] or request.get('confirmed') is not True:
                raise CoreError('请断开连接、关闭住宅并确认迁移。')
            if action == 'legacy-apply':
                if not self.preview or not self.migration:
                    raise CoreError('请先预览。')
                migration, digest = self.migration
                migration.apply(self.store, normalize_model, digest, confirmed=True,
                                old_stopped=recovery.legacy_stopped)
            else:
                recovery.LegacyMigration.undo(self.store)
            self.preview = self.migration = None
            self.settings['residential'] = self.store.load(normalize_model)[2].get('residential')
        elif action == 'legacy-preview':
            self.preview = None
            migration = recovery.LegacyMigration(request.get('directory'))
            preview = migration.preview()
            self.migration = (migration, preview['digest'])
            self.preview = {key: preview[key] for key in ('protocol', 'credentials', 'markers')}
        elif action == 'import':
            self.import_source(request.get('source'), request.get('kind'))
        elif action in ('activate', 'refresh', 'remove', 'rename'):
            identifier = request.get('subscription')
            record = self.catalog.get(identifier)
            if record is None:
                raise CoreError('找不到订阅。')
            if action == 'activate' and identifier != self.active:
                self._activate(identifier, record)
            elif action == 'rename':
                name = request.get('title')
                if not isinstance(name, str) or not name.isprintable() or len(name.strip()) > 80:
                    raise CoreError('订阅名称最多 80 个可显示字符。')
                updated = dict(record, alias=name.strip())
                self._publish({**self.catalog, identifier: updated}, self.active)
            elif action == 'refresh':
                protected = self.session and identifier == self.active and (self.gate or self.browser.record)
                if protected:
                    self.browser.revoke()
                    if self.gate:
                        self.gate.revoke()
                try:
                    self.import_source(record['source'], record['kind'], identifier)
                except Exception:
                    if protected and self.session:
                        self._restore_current()
                    raise
            elif action == 'remove':
                remaining = dict(self.catalog)
                del remaining[identifier]
                active = self.active
                if identifier == active:
                    self.disconnect()
                    self.delays = []
                    active = next(iter(remaining), None)
                self._publish(remaining, active)
        elif action in ('bind-firefox', 'unbind-firefox'):
            if self.session:
                raise CoreError('绑定或解除 Firefox 前请先断开连接。')
            directory = request.get('directory') if action == 'bind-firefox' else None
            if action == 'bind-firefox' and not isinstance(directory, str):
                raise CoreError('请选择 Firefox 个人配置目录。')
            self.browser.change(directory, lambda record: self._publish(
                self.catalog, self.active, dict(self.settings, firefox=record)))
        elif action == 'app':
            if self.session:
                raise CoreError('修改应用策略前请先断开连接。')
            path, policy = request.get('path'), request.get('policy')
            apps = [row for row in self.settings['apps'] if row['path'] != path]
            if policy != 'default':
                row = application(path, policy)
                if any(scope(item['path']) == scope(row['path']) for item in apps):
                    raise CoreError('该应用包已设置策略。')
                apps.append(row)
            self._publish(self.catalog, self.active, dict(self.settings, apps=apps))
        elif action == 'switch-takeover':
            self._timed('takeoverMs', self._switch_takeover, request)
        elif action == 'connect':
            if self.session is not None or self.profile is None:
                raise CoreError('请先导入订阅，并确认当前处于断开状态。')
            try:
                self._check_cancel()
                self.home_check = {}
                if request.get('takeover') == 'tun' and not TUN_LAB:
                    raise CoreError('TUN 尚未完成授权与路由恢复验收，暂未开放。')
                self.network.prepare(request.get('takeover', 'local'),
                                     bool(self.settings['apps'] or self.browser.record),
                                     **self._takeover_options(request))
                port = request.get('port', 0)
                if self.settings['apps']:
                    if type(port) is not int or not (port == 0 or 1024 <= port <= 65535):
                        raise CoreError('端口必须留空或填写 1024–65535。')
                    self.gate = AppGate(self.core, port, self.settings['apps'])
                    port = 0
                if self.network.pending == 'tun':
                    self._timed('takeoverMs', self.network.confirm, 'tun', port)
                    return
                self._timed('coreMs', self.core.start, port)
                self._check_cancel()
                self.session = subscriptions.ConfigSession(self.core, self.core.api)
                self.live = self._timed('policyMs', self._apply, self.profile)
                self._arm()
                # Both takeovers require an explicit mode on the power switch.
                if self.network.pending != 'local':
                    self._check_cancel()
                    self._timed('takeoverMs', self.network.confirm, self.network.pending,
                                self.gate.port if self.gate else self.core.port)
            except Exception:
                self.disconnect()
                raise
        elif action == 'disconnect':
            self.disconnect()
        elif action == 'auto-front':
            self.automation.choose_front(request.get('group', ''), request.get('mode'))
        elif action == 'select':
            if self.profile is None:
                raise CoreError('请先导入订阅。')
            self._select(request.get('group'), request.get('node'))
        elif action in ('normal', 'front', 'residential', 'residential-profile'):
            self.preferences(request)
        elif action == 'check-residential':
            self.check_residential(request.get('group'))
        elif action == 'dashboard':
            if self.session is None:
                raise CoreError('请先连接本机代理。')
            key = request.get('key')
            keys = list(dashboard.SITES) if key == 'all' else [key]
            if any(item not in dashboard.SITES and item != 'ip' for item in keys):
                raise CoreError('无法识别测试目标。')
            if key == 'ip':
                self.automation.manual_ip()
            else:
                results = dashboard.probe_all(self.core, keys)
                self._check_cancel()
                self.dashboard_results.update(results)
        elif action in ('measure', 'measure-group'):
            self.measure(request.get('group'), request.get('node'), request.get('url'),
                         action == 'measure-group')
        elif action == 'probe':
            if self.session is None:
                raise CoreError('请先连接本机代理。')
            self.probe_evidence = None
            self.probe_evidence = self.core.probe(request.get('url'), request.get('expected'))
            if not self.probe_evidence:
                raise CoreError('收到的响应与预期不符，请核对实际转发线路。')
        else:
            raise CoreError('不支持的操作。')


def send(state=None, error=None, identifier=None):
    message = {'id': identifier, 'state': state, 'error': error}
    print(json.dumps(message, ensure_ascii=True), flush=True)


def serve(client, cancel):
    requests = queue.Queue(maxsize=16)
    closing = threading.Event()

    def worker():
        while not closing.is_set():
            request = requests.get()
            if request is None or closing.is_set():
                break
            if cancel.is_set():
                error = '操作已取消。'
                cancel.clear()
            else:
                error = None
                try:
                    if request.get('action') != 'status':
                        client.automation.interrupt.clear()
                    client.handle(request)
                except (CoreError, browser.binding.ProfileError, core_api.ControllerError, config_model.ConfigError,
                        subscription_fetch.FetchError) as exc:
                    error = str(exc)
                except (OSError, ValueError, TypeError):
                    error = '无法完成操作，请检查文件、地址和端口。'
                except Exception:
                    client.disconnect()
                    error = '后台遇到异常，已关闭代理入口。'
                finally:
                    cancel.clear()
            send(client.state(), error, request.get('id'))

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        send(client.state())
        for line in iter(lambda: sys.stdin.buffer.readline(16385), b''):
            if len(line) > 16384:
                break
            try:
                request = json.loads(line)
            except ValueError:
                continue
            if not isinstance(request, dict):
                continue
            if request.get('action') == 'cancel':
                client.cancel_operation()
                continue
            if request.get('action') != 'status':
                client.automation.interrupt.set()
            requests.put(request)
    except BrokenPipeError:
        pass
    finally:
        closing.set()
        client.cancel_operation()
        try:
            requests.put_nowait(None)
        except queue.Full:
            pass
        thread.join()
        client.disconnect()
        client.network.shutdown()
        client.browser.close()


def main():
    os.umask(0o077)
    if len(sys.argv) not in (6, 7):
        raise SystemExit(2)
    root, binary, digest, socket_tool, vault_tool = sys.argv[1:6]
    root = Path(root)
    try:
        private_directory(root)
        with open(root / 'writer.lock', 'a+b', opener=lambda path, flags: os.open(
                path, flags | os.O_NOFOLLOW, 0o600)) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cancelled = threading.Event()
            core = Core(root, Path(binary), digest, Path(socket_tool))
            key = None
            if len(sys.argv) == 7:
                key = Path(sys.argv[6]).read_bytes()
                if len(key) != 32:
                    raise CoreError('测试密钥无效。')
            store = Catalog(root, Path(vault_tool), key)
            enabled = (key is None and (HERE / 'system-proxy').is_file() and
                       (not TUN_LAB or (HERE / 'tun-lease').is_file()))
            serve(Client(core, cancelled, store, network_enabled=enabled), cancelled)
    except BlockingIOError:
        send(error='已有一个 RelayHarbor 实例在运行，请打开现有窗口。')
    except CoreError as exc:
        send(error=str(exc))
    except OSError:
        send(error='无法打开独立版数据目录。')


if __name__ == '__main__':
    main()
