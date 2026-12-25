"""Dashboard probes through the identity-checked Darwin mixed port."""

from concurrent.futures import ThreadPoolExecutor
import http.client
import socket
import ssl
import threading
import time

from dashboard_probe import IP_HOST, SITES, flow_summary, parse_ip


class VerifiedTunnel(http.client.HTTPSConnection):
    def __init__(self, core, destination):
        super().__init__('127.0.0.1', core.port, timeout=5, context=ssl.create_default_context())
        self.core = core
        self.set_tunnel(destination, 443, headers={'Host': destination + ':443'})

    def _tunnel(self):
        if not self.core.owns(self.port, self.sock.getsockname()[1], wait=0.4):
            raise ConnectionError('Could not verify proxy socket.')
        super()._tunnel()


def _exit_path(connection, homes, nodes):
    # Only attribute the live IPinfo socket. A selected node elsewhere in a
    # subscription is not evidence that this request passed through it.
    port = connection.sock.getsockname()[1]
    try:
        for attempt in range(3):
            if attempt:
                time.sleep(.04)
            for item in connection.core.api.connections().get('connections') or []:
                meta = item.get('metadata') or {}
                if (meta.get('sourceIP') == '127.0.0.1' and str(meta.get('sourcePort')) == str(port)
                        and str(meta.get('inboundPort')) == str(connection.port)
                        and meta.get('host') == IP_HOST and str(meta.get('destinationPort')) == '443'):
                    chain = item.get('chains') or []
                    if not isinstance(chain, list):
                        return {}
                    home = next((name for name in chain if name in homes), None)
                    if home:
                        front = homes[home]
                        return dict(residential=True, viaNode=front if front in nodes else None)
                    if 'DIRECT' in chain:
                        return dict(direct=True)
                    node = next((name for name in chain if name in nodes), None)
                    if node:
                        return dict(viaNode=node)
    except Exception:
        pass
    return {}


def probe(core, key, homes=None, nodes=None):
    host = IP_HOST if key == 'ip' else SITES[key]
    now = time.monotonic()
    try:
        if not core.owns(core.port):
            raise ConnectionError
        with_connection = VerifiedTunnel(core, host)
        try:
            is_ip = key == 'ip'
            if is_ip:
                with_connection.connect()
                route = {'residential': False, **_exit_path(with_connection, homes or {}, nodes or set())}
            with_connection.request('GET' if is_ip else 'HEAD', '/json' if is_ip else '/',
                                    headers={'User-Agent': 'RelayHarbor/macOS', 'Cache-Control': 'no-cache',
                                             'Accept-Encoding': 'identity', 'Connection': 'close'})
            with with_connection.getresponse() as reply:
                status = reply.status
                if is_ip:
                    if status != 200:
                        return dict(status='limited' if status in (403, 429) else 'response', http=status)
                    if reply.getheader('Content-Encoding', 'identity') != 'identity':
                        raise ValueError
                    return dict(parse_ip(reply.read(8193)), status='ok', **route,
                                at=time.strftime('%H:%M:%S'))
                outcome = ('ok' if 200 <= status < 300 else 'redirect' if 300 <= status < 400
                           else 'limited' if status in (401, 403, 429, 451) else 'response')
                return {'status': outcome, 'http': status, 'ms': max(1, round((time.monotonic() - now) * 1000))}
        finally:
            with_connection.close()
    except (TimeoutError, socket.timeout):
        return {'status': 'timeout'}
    except ssl.SSLError:
        return {'status': 'tls'}
    except (OSError, ValueError, http.client.HTTPException):
        return {'status': 'failed'}


def probe_all(core, keys):
    with ThreadPoolExecutor(max_workers=len(keys)) as pool:
        return dict(zip(keys, pool.map(lambda key: probe(core, key), keys)))


class Traffic:
    def __init__(self):
        self.last = None
        self.samples = []
        self._flows = []
        self.captured = 0

    @property
    def flows(self):
        return self._flows if time.monotonic() - self.captured <= 6 else []

    def update(self, core, profile, policy):
        data = core.api.connections()
        targets = policy.atlas_dialers() if policy else {}
        residential = getattr(policy, 'profile', None)
        endpoint = (residential['server'], residential['port']) if residential else None
        self.captured = time.monotonic()
        bridge = getattr(policy, 'xray', None)
        self._flows = flow_summary(data, set(profile['model'].proxy_names()), targets, endpoint,
                                   bridge.upstream if bridge else None) or []
        down, up = data.get('downloadTotal'), data.get('uploadTotal')
        if type(down) is not int or type(up) is not int:
            return
        now = time.monotonic()
        if self.last:
            timestamp, old_down, old_up = self.last
            if now - timestamp < 0.75:
                return
            self.samples = [sample for sample in self.samples if now - sample[0] <= 60]
            self.samples.append((now, max(0, round((down - old_down) / (now - timestamp))),
                                 max(0, round((up - old_up) / (now - timestamp)))))
        self.last = (now, down, up)


class OpeningProbe:
    """Like Windows, seal the direct request before takeover, never wait for its reply."""
    def __init__(self):
        self.sealed = threading.Event()
        self.pending = {'status': 'pending'}
        self.deadline = time.monotonic() + 3.5
        self.result = None
        try:
            threading.Thread(target=self._sample, name='ip-opening', daemon=True).start()
        except RuntimeError:
            self.result = {'status': 'failed'}

    def _sample(self):
        try:
            value = baseline(self.sealed)
        except Exception:
            value = {'status': 'failed'}
        if time.monotonic() < self.deadline:
            self.result = value

    def poll(self):
        if self.result is not None:
            return self.result
        if time.monotonic() >= self.deadline:
            self.sealed.set()
            return {'status': 'timeout'}
        return self.pending


def baseline(sealed):
    """Only an already submitted direct query may finish after takeover."""
    conn = http.client.HTTPSConnection(IP_HOST, timeout=3, context=ssl.create_default_context())
    try:
        conn.auto_open = False
        if sealed.is_set():
            return {'status': 'timeout'}
        conn.connect()
        if sealed.is_set():
            return {'status': 'timeout'}
        conn.request('GET', '/json', headers={'Connection': 'close', 'Accept-Encoding': 'identity',
                                              'Cache-Control': 'no-cache', 'User-Agent': 'RelayHarbor/macOS'})
        with conn.getresponse() as response:
            if response.status == 200 and response.getheader('Content-Encoding', 'identity') == 'identity':
                return dict(parse_ip(response.read(8193)), status='ok', at=time.strftime('%H:%M:%S'))
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return {'status': 'failed'}


def diagnose(core, key, url, log):
    import base64
    import hashlib
    import secrets
    from dashboard_probe import _endpoint

    started = time.monotonic()
    phase = 'URL'
    domain = ''
    code = None
    sock = None
    timings = []
    def mark():
        timings.append(phase + ' ' + str(round((time.monotonic() - started) * 1000)) + ' ms')
    try:
        secure, domain, port, host, path = _endpoint(key, url)
        if port in (core.control_port, core.port):
            raise ValueError
        phase = 'CONNECT'
        if not core.owns(core.port):
            raise ConnectionError
        sock = socket.create_connection(('127.0.0.1', core.port), timeout=6)
        if not core.owns(core.port, sock.getsockname()[1], wait=0.4):
            raise ConnectionError
        address = f'{domain}:{port}'
        sock.sendall(f'CONNECT {address} HTTP/1.1\r\nHost: {address}\r\n\r\n'.encode('ascii'))
        with http.client.HTTPResponse(sock) as reply:
            reply.begin()
            code = reply.status
            if code != 200:
                raise ConnectionError
        mark()
        code = None
        if secure:
            phase = 'TLS'
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=domain)
            mark()
        phase = 'WebSocket' if key == 'ws' else 'HEAD'
        headers = ['Host: ' + host, 'User-Agent: RelayHarbor/macOS']
        if key == 'ws':
            nonce = base64.b64encode(secrets.token_bytes(16)).decode('ascii')
            headers.extend(['Connection: Upgrade', 'Upgrade: websocket', 'Sec-WebSocket-Version: 13',
                            'Sec-WebSocket-Key: ' + nonce])
        else:
            headers.append('Connection: close')
        lines = [('GET' if key == 'ws' else 'HEAD') + ' ' + path + ' HTTP/1.1', *headers, '', '']
        sock.sendall('\r\n'.join(lines).encode('ascii'))
        with http.client.HTTPResponse(sock) as reply:
            reply.begin()
            code = reply.status
            status = 'ok' if 200 <= code < 400 else 'response'
            if key == 'ws':
                accept = base64.b64encode(hashlib.sha1(
                    (nonce + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')).digest()).decode()
                valid = (code == 101 and reply.getheader('Upgrade', '').lower() == 'websocket'
                         and 'upgrade' in [v.strip().lower() for v in reply.getheader('Connection', '').split(',')]
                         and reply.getheader('Sec-WebSocket-Accept') == accept
                         and not reply.getheader('Sec-WebSocket-Extensions')
                         and not reply.getheader('Sec-WebSocket-Protocol'))
                status = 'ok' if valid else 'handshake'
    except (socket.timeout, TimeoutError):
        status = 'timeout'
    except (OSError, ValueError, http.client.HTTPException):
        status = 'failed'
    finally:
        if sock:
            sock.close()
    mark()
    row = dict(phase=phase, status=status, http=code, ms=round((time.monotonic() - started) * 1000),
               detail=' · '.join(timings))
    log.emit('request', domain=domain, **row)
    return row


def home_status(core, bridge, profile, destination):
    """Confirm an HTTP proxy's status only through the authenticated test listener."""
    import diagnostics
    listener = bridge.listener()
    port = listener['port']
    try:
        if not core.owns(port, wait=0.4):
            return None
        with socket.create_connection(('127.0.0.1', port), timeout=3) as sock:
            if not core.owns(port, sock.getsockname()[1], wait=0.4):
                return None
            front = diagnostics.request(sock, 'CONNECT', diagnostics.endpoint(profile), listener['users'][0])
            if front['code'] == 200:
                return diagnostics.request(sock, 'CONNECT', destination + ':443', profile)['code']
    except (OSError, ValueError, http.client.HTTPException):
        return None
