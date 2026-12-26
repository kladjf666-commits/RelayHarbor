"""Opt-in front health checks and in-memory public IP observations for the desktop."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from contextlib import closing
import http.client
import threading
import time

import core_api
import dashboard_probe
import https_trust
import subscription_vault
import subscriptions


TEST_URLS = ('https://cp.cloudflare.com/generate_204', 'https://www.gstatic.com/generate_204')
CHANGES = {'select', 'set_front', 'switch', 'sub_switch', 'set_mode', 'mode',
           'residential_set', 'set_residential', 'switch_residential', 'residential_mode', 'set_residential_mode'}


def baseline(sealed):
    """Only called before connecting. A live tunnel never falls back to this path."""
    with closing(http.client.HTTPSConnection(dashboard_probe.IP_HOST, timeout=3,
                                     context=https_trust.client_context())) as conn:
        # Only an already established, pre-takeover TLS connection may finish
        # after activation. Never open a replacement over the new route.
        conn.auto_open = False
        if sealed.is_set():
            raise TimeoutError()
        conn.connect()
        if sealed.is_set():
            raise TimeoutError()
        conn.request('GET', '/json', headers={'User-Agent': 'RelayHarbor/1.0',
                     'Accept-Encoding': 'identity', 'Connection': 'close'})
        with conn.getresponse() as response:
            if response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity':
                raise ValueError()
            return dict(dashboard_probe.parse_ip(response.read(8193)), status='ok', at=time.strftime('%H:%M:%S'))


class OpeningProbe:
    """One direct observation per connect. The worker never writes session state."""
    def __init__(self):
        self.sealed = threading.Event()
        self.pending = {'status': 'pending'}
        self.started = time.monotonic()
        self.finished = None
        self.done = threading.Event()
        self.value = None
        try:
            threading.Thread(target=self._sample, daemon=True, name='ip-opening').start()
        except RuntimeError:
            self.value = {'status': 'failed'}
            self.finished = time.monotonic()
            self.done.set()

    def _sample(self):
        try:
            self.value = baseline(self.sealed)
        except TimeoutError:
            self.value = {'status': 'timeout'}
        except Exception:
            self.value = {'status': 'failed'}
        finally:
            self.finished = time.monotonic()
            self.done.set()

    def poll(self):
        if self.done.is_set() and self.finished - self.started < 3.5:
            return self.value
        if time.monotonic() - self.started >= 3.5:
            self.sealed.set()
            return {'status': 'timeout'}
        return self.pending


def current(s):
    """Return the effective leaf and its selector. Never guess a node from metadata."""
    if not s.connected or not s.model:
        return '', ''
    groups = {g['name']: g for g in s._group_rows()}
    group = s._picked_group(s.source_key)
    if s._residential_active:
        name = s._home_speed_route(list(groups.values()))[1]
    elif s.mode == 'global':
        name = s._effective_front()
    elif s.mode == 'rule':
        if group not in groups:
            group = next((k for k, g in groups.items() if not g['readOnly']), '')
        name = group
    else:
        return '', ''
    visited = set()
    while name in groups and name not in visited:
        visited.add(name)
        name = groups[name]['now']
    return (name if name in s.model.proxy_names() else ''), group


def identity(s):
    if not s.connected:
        return None
    return (s.active_id, s._loaded_snapshot_sha, id(s.host), id(s._active_builder),
            s.mode, s._residential_active, current(s))


def selectable_group(model, node, preferred=''):
    groups = sorted(model.proxy_groups, key=lambda g: g['name'] != preferred)
    return next((g['name'] for g in groups if g['type'] == 'select'
                 and node in model.expected_group_members(g)), '')


class Abort(Exception):
    pass


class Watch:
    def __init__(self):
        self.opening = None
        self.auto_ip = self.nodes = self.subs = False
        self.origin = self.previous = self.last = self.route = None
        self.query_due = False
        self.message = ''
        self.next_check = 0
        self.failures = 0
        self.worker = self.pending = None
        self.cancel = threading.Event()
        self.temp = None

    def reset(self):
        self.cancel.set()
        self.pending = None
        self.failures = 0
        self.next_check = time.monotonic() + 30
        self.message = ''

    def configure(self, settings):
        if not isinstance(settings, dict):
            return
        auto_ip = settings.get('ip') is True
        nodes = settings.get('nodes') is True
        subs = nodes and settings.get('subscriptions') is True
        if (nodes, subs) != (self.nodes, self.subs):
            self.reset()
        self.nodes, self.subs = nodes, subs
        if auto_ip != self.auto_ip:
            self.query_due = auto_ip
        if not auto_ip:
            self.cancel_opening()
            self.origin = self.previous = self.last = None
        self.auto_ip = auto_ip

    def seal_opening(self):
        if self.opening is not None:
            self.opening.sealed.set()

    def cancel_opening(self):
        self.seal_opening()
        self.opening = None

    def _collect_opening(self, s):
        task = self.opening
        if task is None or self.origin is not task.pending:
            return
        value = task.poll()
        if value is task.pending:
            return
        self.origin = value
        if self.previous is task.pending:
            self.previous = value
        self.opening = None
        s._diag.log.emit('ip.before', action='connect', status=value.get('status'),
                         ms=round(1000 * ((task.finished or time.monotonic()) - task.started)))

    def view(self):
        return dict(origin=self.origin, previous=self.previous, automatic=self.auto_ip,
                    message=self.message, checking=bool(self.worker and self.worker.is_alive()))

    def before(self, s, action):
        if action not in ('read', 'speed', 'delay_status', 'dashboard_probe', 'delay', 'delay_start'):
            self.reset()
        if not self.auto_ip:
            return None
        opening = action == 'connect' and not s.connected and s.model is not None
        if opening:
            self.cancel_opening()
            self.opening = OpeningProbe()
            return self.opening.pending
        if not (s.connected and action in CHANGES):
            return None
        route = s._dashboard_route(s._group_rows())
        done = threading.Event()
        result = {}

        def sample():
            try:
                value = dashboard_probe.probe('ip', route[0], route[1],
                    lambda port, domain: s._atlas_identify(route, port, domain))
                result.update(value)
            except Exception:
                result['status'] = 'failed'
            finally:
                done.set()

        try:
            threading.Thread(target=sample, daemon=True, name='ip-before').start()
        except RuntimeError:
            return {'status': 'failed'}
        # Do not let an unavailable IP service prevent a route change.
        value = result if done.wait(3.5) else {'status': 'timeout'}
        s._diag.log.emit('ip.before', action=action, status=value.get('status'))
        return value

    def after(self, s, action, before, result):
        with s._lock:
            new = identity(s) if self.auto_ip or self.nodes else None
            if new is None:
                self.cancel_opening()
                if self.route is not None:
                    self.reset()
                self.route = self.origin = self.previous = self.last = None
            else:
                changed = new != self.route
                if changed:
                    self.reset()
                if self.nodes and not new[-1][0]:
                    self.message = '等待可识别的前置节点'
                dashboard = result.get('dashboard', {})
                retry = self.query_due or (not dashboard.get('ip') and self.last is None)
                if self.auto_ip and (changed or retry or (before and action in CHANGES
                        and not result.get('error') and 'frontChoice' not in result)):
                    if action == 'connect':
                        self.origin = before
                    if changed or before:
                        self.previous = before or self.last
                    self.query_due = False
                    self.last = None
                    route = s._dashboard_route(s._group_rows())
                    homes = tuple(s._atlas_dialers())
                    directory = getattr(s.host, 'directory', None) if homes else None
                    observer = (s.host, homes) if directory and isinstance(s.api, core_api.CoreAPI) else None
                    try:
                        s._dashboard.start('ip', route, lambda port, domain: s._atlas_identify(route, port, domain),
                                           residential_dir=directory, observer=observer)
                        result['dashboard'] = s._dashboard.snapshot(route)
                    except Exception as exc:
                        s._diag.log.emit('ip.error', error=type(exc).__name__)
                        result.setdefault('dashboard', {})['ip'] = {'status': 'failed'}
                self.route = new
                if self.auto_ip:
                    ip = result.get('dashboard', {}).get('ip')
                    if ip and ip.get('status') != 'pending':
                        self.last = ip
                    elif not ip and self.last:
                        result.setdefault('dashboard', {})['ip'] = self.last
            self._collect_opening(s)
            result['watch'] = self.view()
        return result

    def ready(self, s):
        return (self.nodes and not s._closed and s.connected and self.route is not None
                and self.route == identity(s) and self.route[-1][0] and not s._diag.active
                and not s._proxy_pending and not s._proxy_repair_required
                and not s._delay.get('active') and not s._dashboard.jobs)

    def tick(self, s):
        # The command thread owns commits. Workers can only propose a replacement.
        with s._lock:
            if not self.ready(s):
                return None
            if self.pending:
                proposal, self.pending = self.pending, None
                if proposal['stamp'] == self.route and time.monotonic() < proposal['until']:
                    return proposal
            if time.monotonic() < self.next_check or self.worker and self.worker.is_alive():
                return None
            self.cancel = threading.Event()
            self.worker = threading.Thread(target=self.scan, args=(s, self.cancel, self.route),
                                           daemon=True, name='front-health')
            try:
                self.worker.start()
            except RuntimeError:
                self.worker = None
                self.message = '检测未启动，稍后重试'
                self.next_check = time.monotonic()+60
        return None

    def scan(self, s, cancel, stamp):
        def check():
            if cancel.is_set() or s._closed:
                raise Abort()

        def measure(host, node, url):
            check()
            api = s.api_factory(host) if s.api_factory else core_api.CoreAPI(host, timeout=5)
            try:
                value = api.delay(node, url, 4000)
                if value < 0:
                    raise Abort()
                return max(1, int(value))
            except core_api.ControllerTimeout:
                return None
            except core_api.ControllerResponseError as exc:
                if exc.info.get('status') in (502, 503, 504):
                    return None
                raise

        def latency(host, node):
            for url in TEST_URLS:
                value = measure(host, node, url)
                if value is not None:
                    return value
            return None

        def scan_pool(host, pool):
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix='health') as workers:
                return list(workers.map(lambda n: latency(host, n), pool))

        def propose(host, model, key, revision, pool, preferred):
            scores = scan_pool(host, pool)
            check()
            ranked = sorted((ms, node) for node, ms in zip(pool, scores) if ms is not None)
            for ms, node in ranked:
                group = selectable_group(model, node, preferred)
                # In rule mode changing an unrelated selector leaves the failed route in use.
                if not pinned and preferred and group != preferred:
                    continue
                if group or pinned:
                    return dict(stamp=stamp, until=time.monotonic()+45, id=key, revision=revision,
                                node=node, group=group, ms=ms), True
            return None, bool(ranked)

        def finish(msg, failures=0, wait=30, pending=None):
            with s._lock:
                check()
                if identity(s) != stamp:
                    raise Abort()
                self.message, self.failures, self.pending = msg, failures, pending
                self.next_check = time.monotonic()+wait
                s._diag.log.emit('watch.check', status=msg, failures=failures)

        try:
            with s._lock:
                check()
                host, model = s.host, s.model
                pinned = s._residential_active or s.mode == 'global'
                backups = [e for e in s.registry['subscriptions'] if e['id'] != s.active_id] if self.subs else []
                node, group = stamp[-1]
            if latency(host, node) is not None:
                finish('前置正常')
                return
            if not self.failures:
                finish('前置首次检测失败，正在等待复测', 1, 15)
                return
            self.message = '前置连续失败，正在检测当前订阅的节点'
            pool = [n for n in model.proxy_names() if n != node]
            proposal, healthy = propose(host, model, stamp[0], stamp[1], pool, group)
            if not healthy and backups:
                # A subscription switch requires two failed passes for *every* leaf.
                if any(ms is not None for ms in scan_pool(host, model.proxy_names())):
                    finish('当前订阅仍有节点响应，稍后重新检测', 1, 15)
                    return
                for entry in backups:
                    check()
                    self.message = '正在用临时内核验证备用订阅'
                    temp = None
                    try:
                        raw = s.vault.read_blob(entry['snapshot_file'], subscription_vault.SNAPSHOT_DIR)
                        if subscription_vault.sha256_hex(raw) != entry['snapshot_sha256']:
                            continue
                        candidate = subscription_vault.normalize_snapshot(raw, entry, s.vault)
                        if not candidate.proxy_names():
                            continue
                        temp = s._new_host(0)
                        # A backup must not be tested through the failing TUN itself.
                        temp.tun_uplink = getattr(host, 'tun_uplink', None)
                        self.temp = temp
                        temp.start()
                        check()
                        api = s.api_factory(temp) if s.api_factory else core_api.CoreAPI(temp, timeout=4)
                        preflight = replace(candidate, rules=['MATCH,REJECT'], sub_rules={}, rule_providers={})
                        subscriptions.ConfigSession(temp, api).preflight(preflight, delay_only=True)
                        proposal, _ = propose(temp, candidate, entry['id'], s._revision(entry),
                                              candidate.proxy_names(), '')
                        if proposal:
                            break
                    except Abort:
                        raise
                    except Exception as exc:
                        s._diag.log.emit('watch.backup_failed', error=type(exc).__name__)
                    finally:
                        if temp:
                            temp.stop()
                        self.temp = None
            check()
            if proposal and latency(host, node) is None:
                finish('已验证备用节点，准备切换', pending=proposal)
            else:
                finish('未找到可安全切换的节点，保留当前线路', wait=60)
        except Abort:
            pass
        except Exception as exc:
            if not cancel.is_set():
                s._diag.log.emit('watch.error', error=type(exc).__name__)
                self.message = '检测未完成，保留当前线路'
                self.next_check = time.monotonic()+60

    def apply(self, s, proposal):
        target = proposal['node']
        key = proposal['id']
        before = self.before(s, 'switch')
        with s._lock:
            if (not self.ready(s) or identity(s) != proposal['stamp']
                    or time.monotonic() > proposal['until']):
                return s.state()
            if key != s.active_id:
                entry = s._entry(key)
                if not self.subs or not entry or s._revision(entry) != proposal['revision']:
                    return s.state()
                result = s.switch_subscription(key, chosen=target, revision=s._switch_token(entry),
                                               automatic=True, target_group=proposal['group'])
            elif proposal['group']:
                result = s.select(proposal['group'], target)
            else:
                result = s.set_front(target)
        success = bool(result.get('connected') and not result.get('error')
                       and s.active_id == key and current(s)[0] == target)
        result = self.after(s, 'switch', before, result)
        self.next_check = time.monotonic()+120
        label = s._entry(key)['name'] + ' · ' if success and key != proposal['stamp'][0] else ''
        self.message = ('已自动切换至 ' + label + target if success else '自动切换未完成，请检查线路')
        s._diag.log.emit('watch.switch', success=success, subscription=key != proposal['stamp'][0])
        result['watch'] = self.view()
        if success:
            s.notice = result['notice'] = self.message
        return result
