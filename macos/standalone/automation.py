"""Route-scoped observations. Only the command thread can change a subscription."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import queue
import threading
import time

import core_api
from core import Core, DarwinAPI, CoreError
import dashboard
import diagnostics
import subscriptions

TARGETS = ('https://cp.cloudflare.com/generate_204', 'https://www.gstatic.com/generate_204')
DEFAULTS = dict(speed=True, ip=True, nodes=False, subscriptions=False, refresh=False, updates=True)
IP_INTERVAL = 60
CHANGES = {'select', 'activate', 'front', 'normal', 'residential', 'check-residential', 'refresh', 'import'}


def current(client):
    if not client.profile:
        return '', ''
    profile = client.profile
    model = profile['model']
    if client.settings['enabled'] or client.settings['normal'] == 'global':
        return profile.get('residentialFront', profile.get('front', '')), ''
    if client.settings['normal'] == 'direct':
        return '', ''
    group = profile.get('picked') or next((g['name'] for g in model.proxy_groups), '')
    node = group
    visited = set()
    while node in model.groups() and node not in visited:
        visited.add(node)
        selected = client.live.get(node, {}).get('now') or profile['choices'].get(node)
        if not selected:
            members = model.expected_group_members(model.groups()[node])
            selected = members[0] if members else ''
        node = selected
    return (node if node in model.proxy_names() else ''), group


def measure(owner, node, url, timeout=4000):
    try:
        delay = DarwinAPI(owner, timeout=2).delay(node, url, timeout)
        if delay < 0:
            raise CoreError('内核延迟数据无效。')
        return dict(node=node, status='success', milliseconds=max(1, int(delay)))
    except core_api.ControllerTimeout:
        return dict(node=node, status='timeout')
    except core_api.ControllerResponseError as exc:
        code = exc.info.get('status')
        if code not in (502, 503, 504):
            raise
        return dict(node=node, status='failed', httpStatus=code)


@contextmanager
def testing_core(owner, model):
    with owner.diagnostic_lock:
        if owner.tun:
            raise CoreError('TUN 使用当前内核检测。')
        temp = Core(owner.root, owner.binary, owner.digest, owner.socket_tool)
        try:
            temp.start()
            subscriptions.ConfigSession(temp, temp.api).preflight(model, delay_only=True)
            yield temp
        finally:
            temp.stop()


def scan(owner, model, node, group, backups, review, stop):
    def check():
        if stop.is_set():
            raise InterruptedError

    def healthy(host, name):
        for url in TARGETS:
            check()
            result = measure(host, name, url)
            if result['status'] == 'success':
                return result['milliseconds']
        return None

    def ranked(host, names):
        with ThreadPoolExecutor(max_workers=4) as workers:
            delays = workers.map(lambda n: healthy(host, n), names)
            return sorted((ms, n) for n, ms in zip(names, delays) if ms is not None)

    def replacement(candidate, scores, preferred):
        for _, name in scores:
            if not group:
                return name, ''
            for item in candidate.proxy_groups:
                if ((not preferred or preferred == item['name']) and item['type'] == 'select'
                        and name in candidate.expected_group_members(item)):
                    return name, item['name']
        return None

    if healthy(owner, node) is not None:
        return 'healthy', None
    if not review:
        return 'review', None
    scores = ranked(owner, [n for n in model.proxy_names() if n != node])
    pick = replacement(model, scores, group)
    key = None
    if not scores and backups:
        if ranked(owner, model.proxy_names()):
            return 'review', None
        if owner.tun:
            # Config changes must run on the serialized command thread.
            return 'backup', None
        for identifier, candidate in backups:
            check()
            try:
                with testing_core(owner, candidate) as temp:
                    pick = replacement(candidate, ranked(temp, candidate.proxy_names()), '')
                if pick:
                    key = identifier
                    break
            except (core_api.ControllerError, CoreError, ValueError):
                continue
    if pick and healthy(owner, node) is None:
        return 'switch', (key, *pick)
    return 'unavailable', None


class SpeedBatch:
    """Only the command thread consumes results. Workers own their API calls."""
    def __init__(self, core, model, live, nodes, url, home):
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.apis = set()
        self.rows = queue.SimpleQueue()
        self.total = len(nodes) + int(bool(home))
        self.done = 0
        self.error = None
        self.thread = threading.Thread(target=self.run, name='manual-speed', daemon=True,
                                       args=(core, model, live, nodes, url, home))
        self.thread.start()

    def cancel(self):
        self.stop.set()
        with self.lock:
            for api in self.apis:
                api.cancel()

    def run(self, core, model, live, nodes, url, home):
        def test(owner, node, target, residential):
            api = DarwinAPI(owner, timeout=2)
            with self.lock:
                if self.stop.is_set():
                    return
                self.apis.add(api)
            try:
                delay = api.delay(node, target, timeout_ms=6500 if residential else 4000)
                row = dict(node=node, status='success', milliseconds=max(1, delay))
            except core_api.ControllerTimeout:
                row = dict(node=node, status='timeout')
            except core_api.ControllerResponseError as exc:
                row = dict(node=node, status='failed', httpStatus=exc.info.get('status'))
            except core_api.ControllerError:
                row = dict(node=node, status='failed')
            finally:
                with self.lock:
                    self.apis.discard(api)
            if not self.stop.is_set():
                self.rows.put((residential, row))

        def batch(owner):
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = []
                if home:
                    futures.append(pool.submit(test, owner, home[0], home[1], True))
                for node in nodes:
                    if self.stop.is_set():
                        break
                    futures.append(pool.submit(test, owner, node, url, False))
                for future in futures:
                    future.result()

        try:
            if live:
                batch(core)
            else:
                with testing_core(core, model) as temp:
                    batch(temp)
        except Exception:
            self.error = '测速未能完成，请检查订阅和内核状态。'


class Automation:
    def __init__(self, client):
        self.client = client
        self.allowed = client.store.test_key is None
        self.options = {**DEFAULTS, **client.settings.get('automation', {})}
        self.jobs = {}
        self.manual = None
        self.route = None
        self.cache = {}
        self.home = None
        self.origin = self.previous = None
        self.message = ''
        self.review = False
        self.due = self.retry = self.refresh_due = 0
        self.interrupt = threading.Event()
        self.ip_route = self.observed = None
        self.ip_due = self.ip_failures = 0
        self.cooldown = 0
        self.backup_offset = 0

    def cancel_speed(self):
        job, self.manual = self.manual, None
        if job:
            job.cancel()
            self.retry = time.monotonic() + 10

    def start_speed(self, nodes, url, home=None):
        self.cancel_speed()
        c = self.client
        for name in nodes:
            self.cache.pop(name, None)
        c.delays = self.results()
        if home:
            self.home = None
        self.manual = SpeedBatch(c.core, c.profile['model'], bool(c.session), nodes, url, home)

    def read_speed(self):
        job = self.manual
        if not job:
            return
        finished = not job.thread.is_alive()
        while True:
            try:
                residential, row = job.rows.get_nowait()
            except queue.Empty:
                break
            if residential:
                self.set_home(row)
            else:
                self.remember([row])
            job.done += 1
        self.client.delays = self.results()
        if finished:
            self.manual = None
            if job.error:
                raise CoreError(job.error)

    def configure(self, options):
        if not isinstance(options, dict) or any(k not in DEFAULTS or type(v) is not bool for k, v in options.items()):
            raise CoreError('自动化参数错误。')
        updated = dict(self.options, **options)
        updated['subscriptions'] &= updated['nodes']
        c = self.client
        c._publish(c.catalog, c.active, dict(c.settings, automation=updated), preserve_check=True)
        self.invalidate(keep_ip=updated['ip'])
        if not updated['ip']:
            self.clear_ip()
        elif not self.options['ip']:
            self.ip_due = 0
        self.options = updated

    def cancel_job(self, key):
        job = self.jobs.pop(key, None)
        if job:
            job[0].set()

    def clear_ip(self):
        self.cancel_job('ip')
        self.origin = self.previous = self.observed = None
        self.client.dashboard_results.pop('ip', None)
        self.ip_due = self.ip_failures = 0

    def invalidate(self, keep_ip=False):
        self.cancel_speed()
        for key in list(self.jobs):
            if key != 'ip' or not keep_ip:
                self.cancel_job(key)
        self.review = False
        self.message = ''
        self.due = time.monotonic() + 30

    def submit(self, key, function):
        if key in self.jobs:
            return
        stop = threading.Event()
        result = []

        def work():
            try:
                value = function(stop)
                if not stop.is_set():
                    result.append(value)
            except Exception as exc:
                if not stop.is_set():
                    self.client.log.emit('auto.error', task=key, error=type(exc).__name__)

        thread = threading.Thread(target=work, name='auto-' + key, daemon=True)
        self.jobs[key] = stop, result, thread
        thread.start()

    def before(self, action):
        c = self.client
        if action in CHANGES or action in ('connect', 'disconnect', 'remove'):
            self.invalidate(keep_ip=action not in CHANGES and action != 'disconnect')
        elif action in ('measure', 'measure-group', 'measure-all', 'quick-speed', 'measure-home'):
            for key in ('speed', 'home'):
                self.cancel_job(key)
            self.retry = time.monotonic() + 10
        if not self.allowed or not self.options['ip']:
            return
        opening = action == 'connect' and not c.session and c.profile
        if not opening and not (c.session and action in CHANGES):
            return
        result = []
        fetch = dashboard.baseline if opening else self.make_ip_probe()

        def observe():
            try:
                result.append(fetch())
            except Exception:
                result.append({'status': 'failed'})

        thread = threading.Thread(target=observe, daemon=True)
        thread.start()
        thread.join(3.5)
        return result[0] if result else {'status': 'timeout'}

    def make_ip_probe(self):
        c = self.client
        homes = c.session.confirmed_policy.atlas_dialers()
        nodes = set(c.profile['model'].proxy_names())
        return lambda: dashboard.probe(c.core, 'ip', homes, nodes)

    def record_ip(self, value):
        # Only publish completed observations on the serialized command thread.
        if value.get('address'):
            if self.observed and self.observed['address'] != value['address']:
                self.previous = self.observed
            self.observed = value
            self.ip_failures = 0
            delay = IP_INTERVAL
        else:
            self.ip_failures += 1
            delay = (5, 15, IP_INTERVAL)[min(2, self.ip_failures - 1)]
        self.client.dashboard_results['ip'] = value
        self.ip_due = time.monotonic() + delay

    def update_ip(self, before, network_changed, schedule_ip):
        c = self.client
        groups = tuple(sorted((name, row.get('now')) for name, row in c.live.items()))
        route = (self.route, groups, c.network.mode)
        changed = route != self.ip_route or network_changed or before is not None
        self.ip_route = route
        if not c.session:
            self.clear_ip()
            return
        if network_changed:
            self.cancel_speed()
            # Keep the connection-time baseline, invalidate prior health evidence.
            self.home = None
            c.home_check = {}
            self.cancel_job('home')
        if changed:
            self.cancel_job('ip')
            c.dashboard_results.pop('ip', None)
            if before and before.get('address'):
                self.previous = before
            elif self.observed:
                self.previous = self.observed
            elif before and not self.previous:
                self.previous = before
            self.observed = None
            self.ip_due = self.ip_failures = 0
        if (schedule_ip and self.allowed and self.options['ip'] and 'ip' not in self.jobs
                and time.monotonic() >= self.ip_due):
            fetch = self.make_ip_probe()
            self.submit('ip', lambda stop: fetch())

    def manual_ip(self):
        self.after(schedule_ip=False)
        self.cancel_job('ip')
        fetch = self.make_ip_probe()
        result = fetch()
        self.client._check_cancel()
        self.record_ip(result)

    def after(self, before=None, network_changed=False, schedule_ip=True):
        c = self.client
        route = (c.active, id(c.profile['model']) if c.profile else None, c.core.instance_id,
                 id(c.session.confirmed_policy) if c.session else None, current(c))
        if route != self.route:
            old = self.route
            self.route = route
            c.diagnosis = {}
            self.invalidate()
            self.home = None
            if not old or old[:3] != route[:3]:
                self.cache.clear()
                c.delays = []
            else:
                c.delays = self.results()
            if c.session and (not old or not old[2]):
                self.origin = before
            c.log.emit('route', connected=bool(c.session), mode=c.settings['normal'],
                       residential=c.settings['enabled'], node=diagnostics.clean(route[-1][0])[:128])
        self.update_ip(before, network_changed, schedule_ip)

    def remember(self, rows):
        now = time.monotonic()
        for row in rows:
            self.cache[row['node']] = (now + (300 if row['status'] == 'success' else 60), row)

    def results(self):
        now = time.monotonic()
        return [row for expiry, row in self.cache.values() if expiry > now]

    def apply(self, proposal):
        c = self.client
        key, node, group = proposal
        key = key or c.active
        record = dict(c.catalog[key], front=node)
        record.pop('residentialFront', None)
        if group:
            record.update(picked=group, choices={**record['choices'], group: node})
        before = self.before('activate')
        if self.interrupt.is_set() or c.cancel.is_set() or current(c) != self.route[-1]:
            return
        try:
            c._activate(key, record)
            self.after(before)
            self.message = '已自动切换至 ' + (record.get('alias') or record['title']) + ' · ' + node
            c.log.emit('watch.switch', success=True)
        except Exception as exc:
            self.message = '自动切换未完成，请检查当前线路'
            c.log.emit('watch.switch', success=False, error=type(exc).__name__)
        self.cooldown = time.monotonic() + 120

    def tun_backup(self):
        """After two failed rounds, probe one bounded batch in the same core."""
        c = self.client
        if not c.core.tun or not self.options['subscriptions'] or self.interrupt.is_set():
            return None
        _, group = current(c)
        batches = []
        for key, record in c.catalog.items():
            if key == c.active:
                continue
            model = record['model']
            names = model.proxy_names()
            for i in range(0, len(names), 4):
                batches.append((key, model, names[i:i+4]))
        if not batches:
            return None
        key, model, names = batches[self.backup_offset % len(batches)]
        self.backup_offset += 1
        # Never route application traffic to an unconfirmed subscription.
        # ConfigSession preserves selected groups and rolls back on discard.
        try:
            c.session.preflight(model, delay_only=True)
            c.core.verify_settings()
            with ThreadPoolExecutor(max_workers=4) as workers:
                rows = workers.map(lambda n: measure(c.core, n, TARGETS[0]), names)
                scores = sorted((r['milliseconds'], r['node']) for r in rows if r['status'] == 'success')
        finally:
            try:
                c.session.discard()
                c._restore_current()
            except Exception:
                c.disconnect()
                raise CoreError('无法恢复原订阅，已断开。') from None
        for _, name in scores:
            if not group:
                return key, name, ''
            for entry in model.proxy_groups:
                if entry['type'] == 'select' and name in model.expected_group_members(entry):
                    return key, name, entry['name']
        return None

    def tick(self, visible=True, group_name='', network_changed=False):
        self.after(network_changed=network_changed)
        self.read_speed()
        ip = self.jobs.get('ip')
        if ip and not ip[2].is_alive():
            del self.jobs['ip']
            self.record_ip(ip[1][0] if ip[1] else {'status': 'failed'})
        c = self.client
        if not self.allowed or not c.profile or c.network.pending != 'local':
            return
        now = time.monotonic()
        for key, (stop, results, thread) in list(self.jobs.items()):
            if key == 'ip' or thread.is_alive():
                continue
            del self.jobs[key]
            if stop.is_set() or not results:
                continue
            value = results[0]
            if key == 'speed':
                self.remember(value)
            elif key == 'home':
                self.set_home(value)
            elif key == 'health':
                status, proposal = value
                if status == 'backup':
                    status = 'unavailable'
                    proposal = self.tun_backup()
                if proposal:
                    self.apply(proposal)
                    return
                self.review = status == 'review'
                self.due = now + (15 if self.review else 30)
                self.message = {'healthy': '前置正常', 'review': '前置未响应，15 秒后复测',
                                'unavailable': '没有可用的备用节点，保留原线路'}[status]
                c.log.emit('watch.check', status=status)
        c.delays = self.results()
        model = c.profile['model']
        node, group = current(c)
        if (self.options['nodes'] and c.session and node and now >= max(self.due, self.cooldown) and
                'health' not in self.jobs):
            backups = [(k, v['model']) for k, v in c.catalog.items()
                       if k != c.active and self.options['subscriptions']]
            self.due = now + 30
            self.submit('health', lambda stop: scan(c.core, model, node, group, backups, self.review, stop))
        if self.options['refresh'] and not c.session and now >= self.refresh_due:
            record = c.profile
            if record['kind'] == 'https' and time.time() - record.get('updated', 0) >= 86400:
                self.refresh_due = now + 86400
                c.import_source(record['source'], 'https', c.active)
                return
        if self.manual or not self.options['speed'] or not visible:
            return
        if now >= self.retry and 'speed' not in self.jobs:
            # Bound each batch so a manual change can preempt a large group.
            selected = model.groups().get(group_name or group)
            members = model.expected_group_members(selected) if selected else model.proxy_names()
            candidates = set(members)
            stars = [n for n in c.profile.get('favorites', []) if n in candidates]
            names = list(dict.fromkeys([node, *stars, *members]))
            if not group_name:
                names = [n for n in names if n][:3]
            known = set(model.proxy_names())
            pending = [n for n in names if n in known and self.cache.get(n, (0,))[0] <= now][:8]
            if pending:
                live = bool(c.session)
                def batch(stop):
                    def run(owner):
                        def one(name):
                            if stop.is_set():
                                raise InterruptedError
                            return measure(owner, name, TARGETS[0])
                        with ThreadPoolExecutor(max_workers=4) as workers:
                            return list(workers.map(one, pending))
                    if live:
                        return run(c.core)
                    with testing_core(c.core, model) as temp:
                        return run(temp)
                self.retry = now + 4
                self.submit('speed', batch)
        if c.session and c.settings['enabled'] and (not self.home or self.home[0] <= now):
            name = self.chain()
            if name:
                self.submit('home', lambda stop: measure(c.core, name, TARGETS[0]))

    def chain(self):
        c = self.client
        if c.session and c.settings['enabled']:
            return next(iter(c.session.confirmed_policy.atlas_dialers()), None)

    def set_home(self, result):
        self.home = (time.monotonic() + (300 if result['status'] == 'success' else 60),
                     dict(result, node='住宅全程'))

    def view(self):
        return dict(speedTotal=self.manual.total if self.manual else 0,
                    speedDone=self.manual.done if self.manual else 0,
                    automation=self.options, watch=self.message, origin=self.origin,
                    previous=self.previous, ipPending='ip' in self.jobs, currentNode=current(self.client)[0],
                    homeDelay=self.home[1] if self.home and self.home[0] > time.monotonic() else None)
