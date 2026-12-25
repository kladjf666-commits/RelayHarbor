"""Manual homepage probes. Nothing runs at import or on a timer."""
import base64
from collections import deque
import hashlib
import http.client
from pathlib import Path
import secrets
from urllib.parse import urlsplit
import ipaddress
import json
import re
import socket
import ssl
import threading
import time

import core_api
import core_host
import https_trust


SITES = {'chatgpt': 'chatgpt.com', 'claude': 'claude.ai',
         'gemini': 'gemini.google.com', 'youtube': 'www.youtube.com'}
IP_HOST = 'ipinfo.io'
IP_BACKUP = 'ipwho.is'


class _ResidentialTrace:
    """Only classify fresh warnings for this exact tunnel. Never expose log text."""
    def __init__(self, directory, observer=None):
        self.path = Path(directory) / 'core.log'
        self.observer = observer
        self.decision = None
        self.monitor = None
        self.client = None
        self.source = None
        self.phase = None
        try:
            self.offset = self.path.stat().st_size
        except OSError:
            self.offset = None

    def watch(self, port, domain):
        if not self.observer:
            return
        host, names = self.observer
        sent = threading.Event()

        def collect():
            try:
                self.decision = self.client.probe_route(port, domain, names, sent)
            except core_api.ControllerError:
                pass
            finally:
                sent.set()

        try:
            # The main controller must stay available for UI refresh and disconnect.
            self.client = core_api.CoreAPI(host, timeout=1)
            worker = threading.Thread(target=collect, daemon=True, name='probe-route')
            worker.start()
            self.monitor = worker
            sent.wait(0.4)
        except (core_api.ControllerError, RuntimeError):
            pass

    def finish(self, result):
        if self.monitor is None:
            return
        self.monitor.join(0.15)
        if self.monitor.is_alive():
            self.client.cancel()
            return
        if result.get('http') or not self.decision:
            return
        result['route'] = self.decision
        if self.decision == 'reject':
            result['status'] = 'rule_reject'

    def classify(self, fallback):
        if self.phase == 'http':
            # TLS succeeded. Earlier dial retries cannot explain a missing HTTP reply.
            return 'http_closed' if fallback == 'closed' else fallback
        if fallback == 'closed' and self.phase in ('local', 'tls'):
            fallback = self.phase + '_closed'
        if self.offset is None or self.source is None:
            return fallback
        try:
            with self.path.open('rb') as log:
                end = log.seek(0, 2)
                log.seek(max(self.offset, end - 16384))
                lines = log.read(16384).decode('utf-8', 'replace').lower().splitlines()
        except OSError:
            return fallback
        marker = self.source + 'error: '
        for line in reversed(lines):
            if 'dial __rh_home_' not in line or marker not in line:
                continue
            reason = line.partition(marker)[2]
            if re.search(r'http need auth|\b407\b|authentication (?:failed|required)|username or password', reason):
                return 'proxy_auth'
            if 'failed to verify certificate' in reason or 'x509:' in reason:
                return 'proxy_cert'
            if 'first record does not look like a tls handshake' in reason:
                return 'proxy_protocol'
            if 'malformed http' in reason or 'invalid http response' in reason:
                return 'proxy_response'
            if 'no such host' in reason or 'dns resolve' in reason:
                return 'proxy_dns'
            if 'timeout' in reason or 'timed out' in reason or 'deadline exceeded' in reason:
                return 'proxy_timeout'
            if 'refused' in reason:
                return 'proxy_refused'
            if any(s in reason for s in ('closed', 'reset by peer', 'broken pipe', 'eof')):
                return 'proxy_closed'
        return fallback


class _OwnedTunnel:
    trace = None

    def _tunnel(self):
        if core_host._loopback_connection_pid(self.sock, self.port) != self.expected:
            raise ConnectionError('port owner changed')
        if self.trace is not None:
            self.trace.phase = 'local'
            self.trace.source = '127.0.0.1:{} --> {}:{} '.format(
                self.sock.getsockname()[1], self._tunnel_host.lower(), self._tunnel_port)
            self.trace.watch(self.sock.getsockname()[1], self._tunnel_host.lower())
        super()._tunnel()
        if self.trace is not None and isinstance(self, http.client.HTTPSConnection):
            # The mixed listener can ACK before the upstream is established.
            self.trace.phase = 'tls'


class _PlainViaCore(_OwnedTunnel, http.client.HTTPConnection):
    def __init__(self, port, pid, domain, destination):
        super().__init__('127.0.0.1', port, timeout=12)
        self.expected = pid
        self.set_tunnel(domain, destination, headers={'Host': f'{domain}:{destination}'})


class _ViaCore(_OwnedTunnel, http.client.HTTPSConnection):
    """CONNECT only to a fixed destination through the current mixed listener."""
    def __init__(self, port, pid, domain, destination=443):
        # TLS cert and hostname checks use the tunnel destination.
        super().__init__('127.0.0.1', port, context=https_trust.client_context(), timeout=12)
        self.expected = pid
        self.set_tunnel(domain, destination, headers={'Host': f'{domain}:{destination}'})

    def connect(self):
        super().connect()
        if self.trace is not None:
            self.trace.phase = 'http'


def _endpoint(key, url):
    if not isinstance(url, str) or not 1 <= len(url) <= 2048 or re.search(r'[\x00-\x20\x7f\\#]', url):
        raise ValueError()
    parsed = urlsplit(url)
    if parsed.scheme not in (('ws', 'wss') if key == 'ws' else ('http', 'https')):
        raise ValueError()
    domain = (parsed.hostname or '').encode('idna').decode('ascii')
    if (parsed.username is not None or not re.fullmatch(r'[a-zA-Z0-9.-]{1,253}', domain)
            or parsed.netloc.endswith(':') or parsed.port == 0):
        raise ValueError()
    secure = parsed.scheme in ('https', 'wss')
    default = 443 if secure else 80
    destination = parsed.port or default
    host = domain if destination == default else f'{domain}:{destination}'
    path = (parsed.path or '/') + ('?' + parsed.query if parsed.query else '')
    if not path.isascii():
        raise ValueError()
    return secure, domain, destination, host, path


def test_link(key, url, port, pid, trace=None):
    try:
        secure, domain, destination, host, path = _endpoint(key, url)
    except (ValueError, UnicodeError):
        return {'status': 'invalid'}
    if not pid or not port or core_host._loopback_listener_pid(port) != pid:
        raise ConnectionError()
    start = time.monotonic()
    conn = (_ViaCore if secure else _PlainViaCore)(port, pid, domain, destination)
    conn.trace = trace
    try:
        headers = {'Host': host, 'User-Agent': 'RelayHarbor/1.0', 'Connection': 'close'}
        if key == 'ws':
            nonce = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
            headers.update({'Connection': 'Upgrade', 'Upgrade': 'websocket',
                            'Sec-WebSocket-Key': nonce, 'Sec-WebSocket-Version': '13'})
        conn.request('GET' if key == 'ws' else 'HEAD', path, headers=headers)
        with conn.getresponse() as res:
            ms = max(1, round(1000 * (time.monotonic() - start)))
            status = 'ok' if 200 <= res.status < 300 else 'response'
            if key == 'ws':
                accept = base64.b64encode(hashlib.sha1(
                    (nonce + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()).decode('ascii')
                valid = (res.status == 101 and res.getheader('Upgrade', '').lower() == 'websocket'
                         and 'upgrade' in [v.strip().lower() for v in res.getheader('Connection', '').split(',')]
                         and res.getheader('Sec-WebSocket-Accept') == accept
                         and not res.getheader('Sec-WebSocket-Protocol')
                         and not res.getheader('Sec-WebSocket-Extensions'))
                status = 'ok' if valid else 'handshake'
            return {'status': status, 'http': res.status, 'ms': ms}
    finally:
        conn.close()


def parse_ip(body, *, backup=False):
    if len(body) > 8192:
        raise ValueError()
    record = json.loads(body.decode('utf-8'))
    if not isinstance(record, dict) or not isinstance(record.get('ip'), str) or '%' in record['ip']:
        raise ValueError()
    if backup:
        if record.get('success') is not True:
            raise ValueError()
        lat, lon = record.get('latitude'), record.get('longitude')
        network, timezone = record.get('connection'), record.get('timezone')
        record = dict(ip=record['ip'], country=record.get('country_code'),
                      region=record.get('region'), city=record.get('city'),
                      org=network.get('org') if isinstance(network, dict) else None,
                      timezone=timezone.get('id') if isinstance(timezone, dict) else None)
        if all(type(value) in (float, int) for value in (lat, lon)):
            record['loc'] = f'{lat},{lon}'
    ip = ipaddress.ip_address(record['ip'])
    if not ip.is_global or ip.is_multicast:
        raise ValueError()

    def field(key):
        value = record.get(key)
        if isinstance(value, str) and re.fullmatch(r"[\w .,&'()/+-]{1,96}", value):
            return value.strip()
        return ''

    # The optional coordinates describe this probe's exit only. Keep city-level precision.
    coords = []
    loc = field('loc')
    if re.fullmatch(r'-?\d{1,2}(?:\.\d+)?,\s*-?\d{1,3}(?:\.\d+)?', loc):
        lat, lon = map(float, loc.split(','))
        if abs(lat) <= 90 and abs(lon) <= 180:
            coords = [round(lat, 1), round(lon, 1)]
    return {'address': str(ip), 'version': 'IPv' + str(ip.version), 'coords': coords,
            'location': ' · '.join(dict.fromkeys(x for x in
                (field('country'), field('region'), field('city')) if x)),
            'organization': field('org'), 'timezone': field('timezone')}


def flow_summary(data, nodes, dialers, endpoint=None, upstream_port=None):
    """Discard destinations, process paths, connection IDs and unknown chain names."""
    counts = {}
    items = data.get('connections')
    if items is None:
        items = []
    if not isinstance(items, list):
        return None
    # Mihomo can emit separate residential and Inner tracker records. Attribute
    # an inner hop only when the endpoint and unambiguous dialer both match.
    inner = set()
    public = []
    for item in items:
        meta = item.get('metadata') if isinstance(item, dict) else None
        if isinstance(meta, dict) and (meta.get('type') == 'Inner' or (
                upstream_port and str(meta.get('inboundPort')) == str(upstream_port))):
            if endpoint and str(meta.get('destinationPort')) == str(endpoint[1]):
                addr = meta.get('host') or meta.get('destinationIP')
                chain = item.get('chains')
                if (isinstance(addr, str) and addr.casefold() == endpoint[0].casefold()
                        and isinstance(chain, list)):
                    inner.update(s for s in chain if isinstance(s, str) and s in nodes)
            continue
        public.append(item)
    for item in public:
        chain = item.get('chains') if isinstance(item, dict) else None
        names = [s for s in chain if isinstance(s, str)] if isinstance(chain, list) else []
        home = next((s for s in names if s in dialers), None)
        node = next((s for s in names if s in nodes), '')
        kind = 'home' if home else 'proxy' if node else 'direct' if 'DIRECT' in names else 'unknown'
        if home and not node and len(inner) == 1 and dialers[home] in inner:
            node = dialers[home]
        key = (kind, node)
        counts[key] = counts.get(key, 0) + 1
    return [{'kind': k, 'node': n, 'count': counts[k, n]}
            for k, n in sorted(counts, key=lambda x: -counts[x])]


def probe(key, port, pid, identify=None, trace=None):
    domain = IP_HOST if key == 'ip' else SITES[key]
    result = _probe_once(key, port, pid, identify, trace, domain)
    if key != 'ip' or result['status'] != 'ip_rate_limit':
        return result
    # Never retry a rejected route or a TLS failure. A 429 from IPinfo is
    # a service quota, not a dead proxy. Verify the second tunnel separately.
    if trace is not None and not result.get('homeTarget'):
        return result
    return _probe_once(key, port, pid, identify, trace, IP_BACKUP,
                       expected_home=result['homeTarget'])


def _probe_once(key, port, pid, identify, trace, domain, *, expected_home=None):
    backup = expected_home is not None
    if not pid or not port or core_host._loopback_listener_pid(port) != pid:
        raise ConnectionError()
    start = time.monotonic()
    conn = _ViaCore(port, pid, domain)
    conn.trace = trace
    try:
        home = ''
        if identify is not None:
            conn.connect()
            try:
                home = identify(conn.sock.getsockname()[1], domain)
            except Exception:
                pass  # No unverified association with a residential route.
        target = home if isinstance(home, str) else ''
        if backup and target != expected_home:
            return dict(status='ip_route_changed')
        conn.request('GET' if key == 'ip' else 'HEAD', '/json' if key == 'ip' and not backup else '/',
                     headers={'User-Agent': 'RelayHarbor/1.0', 'Accept-Encoding': 'identity',
                              'Connection': 'close'})
        with conn.getresponse() as res:
            ms = max(1, round(1000 * (time.monotonic() - start)))
            code = res.status
            if key == 'ip':
                source = IP_BACKUP if backup else 'IPinfo'
                if code != 200:
                    return dict(status='ip_rate_limit' if code == 429 else 'ip_http',
                                http=code, ipSource=source, homeTarget=target)
                try:
                    if res.getheader('Content-Encoding', 'identity') != 'identity':
                        raise ValueError()
                    data = parse_ip(res.read(8193), backup=backup)
                except ValueError:
                    return dict(status='ip_invalid', http=code, ipSource=source)
                return dict(data, status='ok', residential=bool(home),
                            homeTarget=target, ipSource=source, http=code,
                            at=time.strftime('%H:%M:%S'))
            # A redirect/HEAD rejection may be a sign-in or challenge page.
            status = ('ok' if 200 <= code < 300 else 'redirect' if 300 <= code < 400
                      else 'limited' if code in (401, 403, 429, 451) else 'response')
            result = {'status': status, 'http': code, 'ms': ms}
            if identify is not None:
                result['residential'] = bool(home)
            return result
    finally:
        conn.close()


class Dashboard:
    """Called under the session lock. No results enter the persistent registry."""
    def __init__(self, lock):
        self.lock = lock
        self.route = None
        self.results = {}
        self.jobs = {}
        self.slots = threading.BoundedSemaphore(5)
        self.waiting = deque()
        self.draining = False

    def snapshot(self, route):
        if route != self.route:
            self.route = route
            self.results.clear()
            self.jobs.clear()
            self.waiting.clear()
        now = time.monotonic()
        for key, (_, deadline) in list(self.jobs.items()):
            if deadline is not None and now >= deadline:
                del self.jobs[key]
                self.results[key] = {'status': 'timeout'}
        return dict(self.results)

    def start(self, key, route, identify=None, url=None, residential_dir=None, observer=None):
        self.snapshot(route)
        if not route or not isinstance(key, str):
            return
        if key == 'all':
            for item in SITES:
                self.start(item, route, identify=identify, residential_dir=residential_dir, observer=observer)
            return
        if (key not in SITES and key not in ('ip', 'http', 'ws')) or key in self.jobs:
            return
        ticket = object()
        self.jobs[key] = (ticket, None)
        self.results[key] = {'status': 'pending'}

        def run():
            with self.lock:
                if self.jobs.get(key) != (ticket, None):
                    return
                deadline = time.monotonic() + 24
                self.jobs[key] = (ticket, deadline)
                self.results[key] = {'status': 'pending'}
            trace = None
            try:
                args = (key, route[0], route[1])
                kwargs = {}
                if residential_dir:
                    trace = _ResidentialTrace(residential_dir, observer if key in SITES else None)
                    kwargs['trace'] = trace
                if key in ('http', 'ws'):
                    result = test_link(key, url, route[0], route[1], **kwargs)
                else:
                    if identify:
                        kwargs['identify'] = identify
                    result = probe(*args, **kwargs)
            except (TimeoutError, socket.timeout):
                result = {'status': 'timeout'}
            except ssl.SSLCertVerificationError as exc:
                result = {'status': {10: 'expired', 62: 'hostname', 64: 'hostname'}.get(
                    getattr(exc, 'verify_code', None), 'certificate')}
            except (ssl.SSLEOFError, ConnectionResetError, http.client.RemoteDisconnected):
                result = {'status': 'closed'}
            except ssl.SSLError:
                result = {'status': 'tls'}
            except Exception:
                result = {'status': 'failed'}
            if trace and result.get('status') in ('closed', 'failed', 'timeout', 'tls'):
                try:
                    result['status'] = trace.classify(result['status'])
                except Exception:
                    pass  # Optional log evidence must never block the remaining probes.
            if trace:
                trace.finish(result)
            if getattr(self, 'log', None):
                self.log.emit('dashboard.result', key=key, phase=getattr(trace, 'phase', None),
                              **{k: result[k] for k in ('status', 'ms', 'http', 'residential', 'route', 'ipSource') if k in result})
            with self.lock:
                if self.jobs.get(key) == (ticket, deadline):
                    del self.jobs[key]
                    self.results[key] = result if time.monotonic() < deadline else {'status': 'timeout'}

        # All residential probes share the same upstream, including manual IP
        # and link checks. Never enqueue traffic for a route after it is replaced.
        serial = identify is not None or residential_dir is not None
        if serial and self.draining:
            self.waiting.append(run)
            self.results[key] = {'status': 'pending', 'queued': True}
            return
        if not self.slots.acquire(False):
            self.jobs.pop(key, None)
            self.results[key] = {'status': 'busy'}
            return
        if serial:
            self.draining = True

        def worker():
            try:
                current = run
                while True:
                    current()
                    if not serial:
                        return
                    with self.lock:
                        if not self.waiting:
                            self.draining = False
                            return
                        current = self.waiting.popleft()
            finally:
                self.slots.release()

        try:
            threading.Thread(target=worker, daemon=True, name='dashboard-' + key).start()
        except RuntimeError:
            if serial:
                self.draining = False
            self.slots.release()
            del self.jobs[key]
            self.results[key] = {'status': 'failed'}
