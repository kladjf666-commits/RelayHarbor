"""Session timeline and fixed-destination diagnostics. No automatic Internet probes."""
import base64
from collections import deque
import datetime
import http.client
import json
import re
import secrets
import socket
import ssl
import threading
import time
import zipfile
from pathlib import Path

import core_host
import dashboard_probe
import https_trust

CONTROLS = {'cloudflare': 'www.cloudflare.com', 'example': 'example.com'}
LABEL = {'chatgpt': 'ChatGPT', 'claude': 'Claude', 'gemini': 'Gemini',
         'youtube': 'YouTube', 'cloudflare': 'Cloudflare', 'example': 'Example'}
PHASE = {'local': '本机', 'front': '前置监听', 'home': '住宅 CONNECT',
         'tls': 'TLS', 'head': 'HTTP', 'verify': '校验'}
HEADERS = {'server', 'via', 'content-type', 'content-length', 'connection', 'date',
           'x-squid-error', 'cf-ray', 'cf-mitigated', 'retry-after', 'proxy-status',
           'x-brd-error', 'x-brd-err-code', 'x-luminati-error', 'x-proxy-error',
           'x-error', 'x-error-code', 'x-error-message', 'x-oxylabs-error'}


def clean(text):
    text = re.sub(r'(?i)\b(?:https?|ss|vless|trojan|vmess)://[^\s"<>]+', '[URL]', str(text))
    text = re.sub(r'(?i)\b(?:authorization|cookie|password|passwd|token|secret|uuid)\b["\s:=]+.*', '[credential]', text)
    return re.sub(r'[\x00-\x1f\x7f]', ' ', text)[:2048]


def safe_file(path):
    return (not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)()
            and (not path.exists() or path.is_file() and path.stat().st_nlink == 1))


class Timeline:
    limit = 4 * 1024 * 1024
    keep = 8

    def __init__(self, root):
        self.directory = Path(root) / 'diagnostics'
        self.lock = threading.RLock()
        self.session = secrets.token_hex(6)
        self.path = None
        self.issue = ''
        self.last = None
        self.serial = 0
        self.recent = deque(maxlen=512)
        self.emit('session.start')

    def prepare(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.directory.is_symlink() or getattr(self.directory, 'is_junction', lambda: False)():
            raise OSError('redirected directory')

    def files(self):
        return sorted(p for p in self.directory.glob('trace-*.jsonl')
                      if re.fullmatch(r'trace-\d{20}-[0-9a-f]{12}\.jsonl', p.name) and safe_file(p))

    def emit(self, event, **fields):
        with self.lock:
            try:
                now = datetime.datetime.now(datetime.timezone.utc)
                self.serial += 1
                row = dict(time=now.isoformat(timespec='milliseconds'), session=self.session,
                           seq=self.serial, event=event, **fields)
                line = (json.dumps(row, ensure_ascii=False) + '\n').encode('utf8', 'replace')
                self.prepare()
                if (not self.path or not safe_file(self.path) or not self.path.exists()
                        or self.path.stat().st_size + len(line) > self.limit):
                    new = self.directory / ('trace-' + now.strftime('%Y%m%d%H%M%S%f') + '-' + self.session + '.jsonl')
                    with new.open('xb') as f:
                        f.write(line)
                    self.path = new
                    for old in self.files()[:-self.keep]:
                        old.unlink()
                else:
                    with self.path.open('ab') as f:
                        f.write(line)
                if event in ('xray.log', 'mihomo.log'):
                    for entry in fields.get('lines', [fields.get('line')]):
                        self.recent.append((self.serial, fields.get('pid'), entry))
                self.issue = ''
            except Exception as exc:
                self.issue = '日志写入失败 · ' + type(exc).__name__

    def export(self):
        with self.lock:
            self.prepare()
            target = self.directory / ('Report-' + time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3) + '.zip')
            with zipfile.ZipFile(target, 'x', zipfile.ZIP_DEFLATED) as archive:
                for path in self.files()[-self.keep:]:
                    if path.stat().st_size <= self.limit:
                        archive.write(path, path.name)
            return target.name

    def core(self, host, final=False):
        """Copy new Mihomo warnings before its temporary work directory goes away."""
        if not host or not getattr(host, 'directory', None):
            return
        try:
            with self.lock:
                path = Path(host.directory) / 'core.log'
                if not safe_file(path):
                    return
                with path.open('rb') as f:
                    end = f.seek(0, 2)
                    start = getattr(host, '_diag_offset', 0)
                    if end < start:
                        start = 0
                    if end - start > 262144:
                        self.emit('mihomo.gap', bytes=end-start-262144)
                        start = end - 262144
                    f.seek(start)
                    data = f.read(end-start)
                    if not final and not data.endswith(b'\n') and len(data) < 262144:
                        data = data[:data.rfind(b'\n')+1]
                    host._diag_offset = start + len(data)
                lines = data.decode('utf8', 'replace').splitlines()
                for i in range(0, len(lines), 30):
                    self.emit('mihomo.log', pid=host.pid, lines=[clean(s) for s in lines[i:i+30]])
        except Exception:
            pass

    def xray(self, proc, profile):
        self.emit('xray.start', pid=proc.pid)
        password = profile.get('password')

        def drain():
            try:
                with proc.stdout as stream:
                    for raw in iter(lambda: stream.readline(8192), b''):
                        line = raw.decode('utf8', 'replace')
                        if password:
                            line = line.replace(password, '[credential]')
                        self.emit('xray.log', pid=proc.pid, line=clean(line.rstrip()))
            except (OSError, ValueError):
                pass
            finally:
                self.emit('xray.stream.end', pid=proc.pid, exitCode=proc.poll())
        threading.Thread(target=drain, name='xray-log', daemon=True).start()

    def evidence(self, after, domain, outcome, host, bridge):
        source = outcome.get('verify', {}).get('source')
        if not source:
            return ''
        with self.lock:
            recent = [(pid, line) for seq, pid, line in self.recent if seq > after]
        # Mihomo includes the ephemeral source port even when a failed dial has
        # no INFO routing event. Do not infer a routing decision from a timestamp.
        for pid, line in reversed(recent):
            if (pid == host.pid and f'127.0.0.1:{source} ' in line and ' error: ' in line):
                return 'Mihomo ' + line.partition(' error: ')[2][:300]
        if not bridge or not getattr(bridge, '_proc', None):
            return ''
        ids = set()
        for pid, line in recent:
            if pid != bridge._proc.pid:
                continue
            found = re.search(r'\[(\d+)\]', line)
            if not found:
                continue
            if f'tcp:{domain}:443' in line:
                ids.add(found[1])
            if found[1] in ids and 'failed to process outbound' in line:
                return 'Xray ' + line.split('common/retry: [')[-1].split('] > common/retry')[0][-260:]
        return ''

    def snapshot(self, session, groups):
        try:
            self.core(session.host)
            profile = getattr(session._active_builder, '_validated_profile', None) or {}
            snap = dict(connected=session.connected, pid=getattr(session.host, 'pid', None),
                        port=getattr(session.host, 'port', None), mode=session.mode,
                        proxy=session._proxy_status, applied=session._proxy_applied,
                        pending=session._proxy_pending is not None, tun=session._tun is not None,
                        home=session._residential_active, policy=session.residential_config.get('mode'),
                        server=profile.get('server'), endpointPort=profile.get('port'),
                        protocol=profile.get('type'), engine=profile.get('engine', 'mihomo'),
                        front=clean(getattr(session._active_builder, 'residential_front', '')),
                        groups=[[clean(g['name']), clean(g['now'])] for g in groups[:128]],
                        rules=session._rule_digest, error=clean(session.error or ''))
            if snap != self.last:
                self.emit('state', **snap)
                self.last = snap
        except Exception:
            pass


def auth(user):
    if not user.get('username'):
        return ''
    raw = (user['username'] + ':' + user.get('password', '')).encode()
    return 'Proxy-Authorization: Basic ' + base64.b64encode(raw).decode('ascii') + '\r\n'


def request(sock, method, address, user=None):
    if any(c in address for c in '\r\n '):
        raise ValueError('invalid address')
    path = address if method == 'CONNECT' else '/'
    extra = auth(user or {}) if method == 'CONNECT' else 'User-Agent: RelayHarbor/1.0\r\nConnection: close\r\n'
    sock.sendall(f'{method} {path} HTTP/1.1\r\nHost: {address}\r\n{extra}\r\n'.encode('ascii'))
    with http.client.HTTPResponse(sock, method=method) as reply:
        reply.begin()
        return dict(code=reply.status, reason=clean(reply.reason),
                    headers={k.lower(): clean(v)[:512] for k, v in reply.getheaders()
                             if k.lower() in HEADERS})


def endpoint(profile):
    host = profile['server']
    if ':' in host and not host.startswith('['):
        host = '[' + host + ']'
    return f"{host}:{profile['port']}"


class Cancelled(Exception):
    pass


def elapsed(start):
    return round((time.monotonic() - start) * 1000)


def probe(host, names, bridge, profile, domain, segmented, log, check, *, entry_tls=False):
    """Two measurements on the same live core. Never dial a remote socket directly."""
    result = {}
    sock = trace = None
    phase = 'verify'
    start = time.monotonic()

    def record(**fields):
        nonlocal start
        result[phase] = fields
        log(phase=phase, ms=elapsed(start), **fields)
        start = time.monotonic()

    try:
        check()
        if segmented:
            if bridge.ingress is not None:
                bridge.verify(host.pid)
            listener = bridge.listener()
            port = listener['port']
        else:
            port = host.port
        if not host.pid or core_host._loopback_listener_pid(port) != host.pid:
            raise ConnectionError('listener owner mismatch')
        sock = socket.create_connection(('127.0.0.1', port), timeout=9)
        if core_host._loopback_connection_pid(sock, port) != host.pid:
            raise ConnectionError('connection owner mismatch')
        source = sock.getsockname()[1]
        if not segmented:
            trace = dashboard_probe._ResidentialTrace(host.directory, (host, names))
            trace.watch(source, domain)
        record(source=source, port=port, pid=host.pid)
        check()
        phase = 'front' if segmented else 'local'
        response = request(sock, 'CONNECT', endpoint(profile) if segmented else domain + ':443',
                           listener['users'][0] if segmented else None)
        record(**response)
        if response['code'] != 200:
            return result
        if entry_tls:
            check()
            phase = 'entry_tls'
            ctx = https_trust.client_context()
            ctx.set_alpn_protocols(['http/1.1'])
            sock = ctx.wrap_socket(sock, server_hostname=profile['server'])
            record(version=sock.version(), cipher=sock.cipher()[0])
            check()
            phase = 'entry_connect'
            record(**request(sock, 'CONNECT', domain + ':443'))
            return result
        if segmented:
            check()
            phase = 'home'
            response = request(sock, 'CONNECT', domain + ':443', profile)
            record(**response)
            if response['code'] != 200:
                return result
        check()
        phase = 'tls'
        ctx = https_trust.client_context()
        sock = ctx.wrap_socket(sock, server_hostname=domain)
        cert = sock.getpeercert()
        record(version=sock.version(), cipher=sock.cipher()[0], issuer=cert.get('issuer'),
               expires=cert.get('notAfter'), alpn=sock.selected_alpn_protocol())
        check()
        phase = 'head'
        record(**request(sock, 'HEAD', domain))
    except Cancelled:
        raise
    except http.client.RemoteDisconnected as exc:
        # RemoteDisconnected also subclasses BadStatusLine. There are no bytes to parse.
        record(error='RemoteDisconnected', reason=clean(exc))
    except http.client.BadStatusLine as exc:
        # Preserve a bare numeric marker separately from an actual HTTP status.
        line = clean(exc.line.rstrip('\r\n'))
        record(error='BadStatusLine', reason=line, rawStatusLine=line)
    except Exception as exc:
        record(error=type(exc).__name__, reason=clean(exc), errno=getattr(exc, 'errno', None),
               winerror=getattr(exc, 'winerror', None), verifyCode=getattr(exc, 'verify_code', None))
    finally:
        if sock is not None:
            sock.close()
        if trace is not None:
            trace.finish(result)
            log(phase='route', route=result.get('route', 'unknown'))
    return result


def describe(result):
    if not result:
        return '未测'
    for phase in PHASE:
        part = result.get(phase, {})
        if part.get('error') == 'BadStatusLine':
            line = part.get('rawStatusLine', part.get('reason', '')).strip()
            if re.fullmatch(r'[0-9]{3}', line):
                return f'{PHASE[phase]} 仅收到「{line}」（非 HTTP 状态行）'
            return PHASE[phase] + ' 响应首行格式错误'
        if part.get('error'):
            return PHASE[phase] + ' ' + {
                'SSLEOFError': 'EOF', 'RemoteDisconnected': '无响应断开',
                'TimeoutError': '超时', 'ConnectionResetError': '重置',
                'SSLCertVerificationError': '证书错误'}.get(part['error'], part['error'])
        if 'code' in part and (phase == 'head' or part['code'] != 200):
            return PHASE[phase] + ' ' + str(part['code'])
    return '未完成'


def explain(rows):
    if any(b.get('home', {}).get('code') == 407 for _, a, b in rows):
        return '住宅入口要求认证（407），已停止后续请求。'
    denied = [k for k, a, b in rows if b.get('home', {}).get('code', 200) != 200]
    if denied:
        return '住宅 CONNECT 返回非 200，见各站状态码和响应头。'
    if any(a.get('route') == 'reject' for _, a, b in rows):
        return '检测到本地规则拒绝，已跳过对应分段请求。'
    if any('head' in b and b['head'].get('code') and not a.get('head', {}).get('code')
           and a.get('route') == 'home' for _, a, b in rows):
        return '同站分段请求成功，主链未收到 HTTP 响应。请核对 Xray 和内核错误。'
    if any(b.get('home', {}).get('code') == 200 and b.get('tls', {}).get('error') for _, a, b in rows):
        return '住宅 CONNECT 成功后 TLS 失败，查看证书或断开错误。'
    failures = [b['home']['error'] for _, a, b in rows if b.get('home', {}).get('error')]
    if failures:
        groups = []
        for error, label in [('RemoteDisconnected', '未返回状态行就断开'), ('BadStatusLine', '响应首行格式错误'),
                             ('TimeoutError', '响应超时'), ('ConnectionResetError', '连接重置')]:
            if error in failures:
                groups.append(f'{failures.count(error)} 站{label}')
        other = sum(e not in ('RemoteDisconnected', 'BadStatusLine', 'TimeoutError', 'ConnectionResetError')
                    for e in failures)
        if other:
            groups.append(f'{other} 站发生其他错误')
        return '住宅 CONNECT 阶段有 ' + '，'.join(groups) + '。这些分段请求尚未进入目标站 TLS。'
    if rows and all(a.get('head', {}).get('code') for _, a, b in rows):
        return '各站主链都收到 HTTP 响应。状态码不代表网页和登录可用。'
    return '证据不足，请核对各阶段日志。'


class Diagnostics:
    def __init__(self, root):
        self.log = Timeline(root)
        self.active = False
        self.stop = threading.Event()
        self.report = ''
        self.exported = ''
        self.worker = None

    def state(self):
        return dict(active=self.active, report=self.report,
                    note=self.log.issue or self.exported)

    def cancel(self):
        if self.active:
            self.stop.set()

    def start(self, session):
        # Called under the session lock. Never hold it during network I/O.
        if self.active:
            return
        host = session.host
        builder = session._active_builder
        if not (session.connected and host and session._residential_active and builder):
            self.report = '请先连接已开启住宅的线路。无需接管系统代理。'
            return
        if session._dashboard.jobs or session._dashboard.draining:
            self.report = '平台测试进行中，请待其完成。'
            return
        names = tuple(session._atlas_dialers())
        profile = builder._validated_profile
        bridge = (builder.xray or builder.check_listener) if profile.get('type') == 'http' else None
        route = session._home_speed_route(session._group_rows())
        session._cancel_delays_locked()
        self.stop.clear()
        self.active = True
        self.exported = ''
        self.report = '正在核对内核和住宅线路…'
        run = secrets.token_hex(5)
        sites = dict(dashboard_probe.SITES, **CONTROLS)
        rows = []

        def check():
            with session._lock:
                if (self.stop.is_set() or session._closed or not session.connected or
                        session.host is not host or session._active_builder is not builder or
                        session._home_speed_route(session._group_rows()) != route):
                    raise Cancelled()

        def render(message):
            lines = [message]
            if not bridge:
                lines.append('当前内核无独立前置监听，仅测试主链。')
            for key, a, b in rows:
                via = {'home': '住宅', 'direct': '直连', 'reject': '规则拒绝'}.get(a.get('route'), '选路未知')
                line = LABEL[key] + '  ·  ' + via + ' ' + describe(a)
                if b:
                    line += '   /   ' + ('CONNECT 200 → ' if b.get('home', {}).get('code') == 200 else '') + describe(b)
                lines.append(line)
                reply = b.get('home', {})
                if reply.get('code', 200) != 200:
                    reason = reply.get('reason', '')
                    hints = [f'{k}={v}' for k, v in reply.get('headers', {}).items()
                             if k.startswith('x-') or k in ('proxy-status', 'server', 'via')]
                    lines.append('    ' + '  '.join([reason, *hints])[:260])
                elif b and 'head' not in b and not (reply.get('error') == 'BadStatusLine'
                        and re.fullmatch(r'[0-9]{3}', reply.get('rawStatusLine', ''))):
                    detail = next((v.get('reason') for v in b.values() if isinstance(v, dict) and v.get('error')), '')
                    lines.append('    ' + str(detail)[:180])
                for part in (a, b):
                    if part.get('evidence'):
                        lines.append('    ' + part['evidence'])
            self.report = '\n'.join(lines)

        def run_tests():
            status = '完成'
            try:
                self.log.emit('check.start', run=run, front=clean(route[1]), segmented=bool(bridge),
                              pid=host.pid, endpoint=endpoint(profile), engine=profile.get('engine'))
                for key in ('chatgpt', 'youtube', 'claude', 'cloudflare', 'gemini', 'example'):
                    domain = sites[key]
                    a, b = {}, {}
                    for split in (False, True):
                        if split and (not bridge or a.get('route') == 'reject'):
                            break
                        check()
                        path = 'split' if split else 'main'
                        render(f'{len(rows)+1}/6  {LABEL[key]} · ' + ('分段检查' if split else '主链检查'))
                        def log(**values):
                            self.log.emit('check.step', run=run, target=domain, path=path, **values)
                        mark = self.log.serial
                        outcome = probe(host, names, bridge, profile, domain, split, log, check)
                        self.log.core(host)
                        if not outcome.get('head', {}).get('code'):
                            evidence = self.log.evidence(mark, domain, outcome, host, None if split else bridge)
                            if evidence:
                                outcome['evidence'] = evidence
                                log(phase='kernel', detail=evidence)
                        if split:
                            b = outcome
                        else:
                            a = outcome
                        check()
                    rows.append((key, a, b))
                    if b.get('home', {}).get('code') == 407:
                        status = '已停止'
                        break
            except Cancelled:
                status = '已取消或线路变化'
            except Exception as exc:
                self.log.emit('check.error', run=run, error=type(exc).__name__, reason=clean(exc))
                status = '检查异常 · ' + type(exc).__name__
            finally:
                with session._lock:
                    render(status + '  ·  ' + explain(rows))
                    self.log.emit('check.end', run=run, summary=self.report)
                    self.active = False

        self.worker = threading.Thread(target=run_tests, name='residential-check', daemon=True)
        try:
            self.worker.start()
        except RuntimeError:
            self.active = False
            self.report = '无法启动检查线程。'


PAIR_SITES = ('chatgpt', 'youtube', 'claude', 'cloudflare', 'gemini', 'example')


def pair_label(out):
    if not out:
        return '未测'
    if out.get('evidence') and 'code' not in out.get('home', {}):
        return '前置拨号异常'
    home = out.get('home', {})
    if home.get('error') == 'BadStatusLine':
        marker = home.get('rawStatusLine', '')
        return '裸 ' + marker if re.fullmatch(r'[0-9]{3}', marker) else '状态行错误'
    if home.get('error') == 'RemoteDisconnected':
        return '隧道无响应'
    return describe(out).replace('住宅 CONNECT ', 'CONNECT ')


def pair_conclusion(results, names):
    notes = []
    for i in (0, 1):
        failed = []
        for k in PAIR_SITES:
            here, other = results[k][i], results[k][1-i]
            if len(here) != 2 or len(other) != 2:
                continue
            if (all(row.get('home') and row['home'].get('code') != 200 for row in here)
                    and all(row.get('home', {}).get('code') == 200 for row in other)):
                failed.append(LABEL[k])
        if failed:
            notes.append('、'.join(failed) + ' 两轮均仅在 ' + names[i] + ' 路径上未建立住宅隧道。')
    all_rows = [o for pairs in results.values() for path in pairs for o in path]
    if any(o.get('home', {}).get('code') == 407 for o in all_rows):
        notes.append('住宅入口要求认证，已停止。')
    if any(o.get('evidence') for o in all_rows):
        notes.append('检测到对应源端口的内核拨号报错，详见日志。')
    if len(all_rows) == 24 and all(o.get('head', {}).get('code') for o in all_rows):
        notes.append('两条线路都完成 TLS 并收到网站响应。网页与登录可用性需另看。')
    return ' '.join(notes) or '未观察到稳定的单侧隧道故障，请查看逐站结果。'


def compare_fronts(routes, profile, timeline, *, timeout=185):
    """Run in AB / BA order, using authenticated loopback listeners pinned to each front."""
    run = secrets.token_hex(5)
    begin = time.monotonic()
    utc = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    results = {key: [[], []] for key in PAIR_SITES}
    sites = dict(dashboard_probe.SITES, **CONTROLS)
    names = [route['name'] for route in routes]
    lines = [f'开始 {utc} UTC    ·    同一 HTTP 住宅配置    ·    两轮交错对照']
    for route in routes:
        lines.append('{}  ·  {}  ·  {}'.format(route['name'], route['protocol'], route['front']))
    timeline.emit('pair.start', run=run, endpoint=endpoint(profile), names=names)

    def check():
        if time.monotonic() - begin >= timeout:
            raise Cancelled()

    stopped = ''
    try:
        entry_checks = []
        for route in routes:
            host = route['host']
            def entry_log(**values):
                timeline.emit('pair.entry', run=run, line=route['name'], corePid=host.pid, **values)
            status = probe(host, (), route['bridge'], profile, sites['example'], True,
                           entry_log, check, entry_tls=True)
            if status.get('entry_tls', {}).get('version'):
                code = status.get('entry_connect', {}).get('code')
                label = 'TLS 已验证，CONNECT ' + str(code or '无响应')
            else:
                failure = status.get('entry_tls', {}).get('error')
                label = {'SSLCertVerificationError': '证书验证失败', 'SSLEOFError': '握手断开',
                         'ConnectionResetError': '握手重置', 'TimeoutError': '握手超时'}.get(
                             failure, failure or '前置监听失败')
            entry_checks.append(route['name'] + ' ' + label)
        lines.append('入口 TLS 检查    ·    ' + '    |    '.join(entry_checks))
        for turn in range(2):
            for key in PAIR_SITES:
                for i in ((0, 1) if turn == 0 else (1, 0)):
                    check()
                    route = routes[i]
                    host = route['host']
                    domain = sites[key]
                    def log(**values):
                        timeline.emit('pair.step', run=run, round=turn+1, target=domain,
                                      line=route['name'], corePid=host.pid, **values)
                    mark = timeline.serial
                    log(phase='start')
                    outcome = probe(host, (), route['bridge'], profile, domain, True, log, check)
                    timeline.core(host)
                    if 'code' not in outcome.get('home', {}):
                        hint = timeline.evidence(mark, domain, outcome, host, None)
                        if hint:
                            outcome['evidence'] = hint
                            log(phase='kernel', detail=hint)
                    results[key][i].append(outcome)
                    code = outcome.get('home', {}).get('code')
                    if code in (407, 429):
                        stopped = '住宅 CONNECT ' + str(code) + '，已停止后续请求。'
                        raise Cancelled()
    except Cancelled:
        if not stopped:
            stopped = '排查已达时间上限，保留已完成的测项。'
    lines.append('')
    for key in PAIR_SITES:
        cells = []
        for name, records in zip(names, results[key]):
            states = [pair_label(row) for row in records]
            if len(states) == 2 and states[0] == states[1]:
                text = states[0] + ' ×2'
            else:
                text = ' / '.join(states) or '未测'
            cells.append(name + ' ' + text)
        lines.append(LABEL[key] + '    ·    ' + '    |    '.join(cells))
    lines.append('')
    if stopped:
        lines.append(stopped)
    lines.append(pair_conclusion(results, names))
    lines.append('HTTP 表示已通过隧道和 TLS，裸数字不是 HTTP 状态码。单侧失败不能区分前置与住宅入口策略。')
    lines.append('记录 ' + run + '    ·    ' + str(timeline.directory))
    summary = '\n'.join(lines)
    timeline.emit('pair.end', run=run, ms=elapsed(begin), summary=summary)
    return summary + ('\n' + timeline.issue if timeline.issue else '')
