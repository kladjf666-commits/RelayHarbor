"""Authenticated HTTP client for the one Mihomo process owned by CoreHost."""
import http.client
import io
import json
import re
import select
import socket
import threading
import time
from urllib.parse import quote

import core_host

_CONTROL_PATH = re.compile(r'/[^\x00-\x20]{1,4095}')


def _controller_failure(method, path, response):
    # Never echo full paths, query strings or Mihomo's raw configuration errors.
    status = response.status
    route = path.partition('?')[0]
    operation = '控制接口请求'
    if method == 'PUT' and route == '/configs':
        operation = '加载内核配置'
        if status == 400:
            try:
                detail = response.read(4096).lower()
            except (OSError, http.client.HTTPException):
                detail = b''
            if b'mmdb' in detail or b'geoip' in detail:
                operation = '加载 GeoIP 分流库或规则'
            elif b'geosite' in detail:
                operation = '加载 GeoSite 分流库或规则'
            elif b'rules[' in detail:
                operation = '加载分流规则'
            elif b'proxy-groups' in detail:
                operation = '加载策略组'
            elif b'proxies[' in detail or b'proxy ' in detail:
                operation = '加载节点配置'
            elif b'listener' in detail:
                operation = '加载监听端口'
            elif b'dns' in detail:
                operation = '加载 DNS 配置'
    elif method == 'PATCH' and route == '/configs':
        operation = '更新内核设置'
    elif method == 'PUT' and route.startswith('/proxies/'):
        operation = '切换策略组节点'
    elif route in ('/configs', '/proxies', '/rules'):
        operation = '读取' + {'/configs':'内核配置', '/proxies':'节点', '/rules':'规则'}[route]
    return ControllerResponseError(f'{operation}失败（HTTP {status}）。', status=status)


def _loopback_alias():
    # Mihomo on Windows expects the display alias, not Python's "loopback_0".
    import ctypes
    api = ctypes.WinDLL('iphlpapi')
    index = ctypes.c_uint32()
    luid = ctypes.c_uint64()
    alias = ctypes.create_unicode_buffer(257)
    addr = int.from_bytes(socket.inet_aton('127.0.0.1'), 'little')
    if (api.GetBestInterface(addr, ctypes.byref(index))
            or api.ConvertInterfaceIndexToLuid(index, ctypes.byref(luid))
            or luid.value >> 48 != 24  # IF_TYPE_SOFTWARE_LOOPBACK
            or api.ConvertInterfaceLuidToAlias(ctypes.byref(luid), alias, ctypes.c_size_t(len(alias)))
            or not alias.value):
        raise ControllerProtocolError('无法核验本机回环网卡，已停止 TUN 转交。')
    return alias.value


def _bind_tun(payload, interface):
    # Keep Internet dials off TUN, but never pin the local Xray hop to the NIC.
    bound = dict(payload, **{'interface-name': interface, 'ipv6': True})
    proxies = payload.get('proxies')
    if isinstance(proxies, list):
        alias = None
        for i, node in enumerate(proxies):
            if not isinstance(node, dict) or node.get('server') not in ('127.0.0.1', '::1', 'localhost'):
                continue
            if alias is None:
                alias = _loopback_alias()
                bound['proxies'] = list(proxies)
            bound['proxies'][i] = dict(node, **{'interface-name': alias})
    return bound


class ControllerError(RuntimeError):
    code = 'controller'

    def __init__(self, message='', **info):
        super().__init__(message)
        self.info = info


class ControllerUnavailable(ControllerError):
    code = 'unavailable'


class ControllerIdentityError(ControllerError):
    code = 'identity'


class ControllerSessionExpired(ControllerError):
    code = 'session_expired'


class ControllerAuthError(ControllerError):
    code = 'auth'


class ControllerTimeout(ControllerError):
    code = 'timeout'


class ControllerProtocolError(ControllerError):
    code = 'protocol'


class ControllerResponseError(ControllerError):
    code = 'response'


class ControllerCancelled(ControllerError):
    code = 'cancelled'


class _ResponseStream(io.RawIOBase):
    """Interruptible HTTPResponse input, including detached Connection: close bodies."""

    def __init__(self, sock, cancelled):
        self._sock = sock
        self._raw = sock.makefile('rb', buffering=0)
        self._cancelled = cancelled
        self._deadline = time.monotonic() + sock.gettimeout()

    def makefile(self, mode):
        # HTTPResponse only asks for a binary read stream.
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, buffer):
        # On Windows shutdown() alone may leave a pending read asleep.
        while not self._cancelled.is_set():
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout()
            if select.select([self._sock], [], [], min(0.1, remaining))[0]:
                return self._raw.readinto(buffer)
        raise ControllerCancelled('控制接口请求已取消。')

    def close(self):
        self._raw.close()
        super().close()


def _version_matches(actual, expected):
    if not isinstance(actual, str) or not isinstance(expected, str) or not expected.strip():
        return False
    wanted = expected.strip().lower()
    if wanted.startswith('v'):
        wanted = wanted[1:]
    return re.search(r'(?<![0-9A-Za-z.])v?' + re.escape(wanted) + r'(?![0-9A-Za-z.])',
                     actual, re.IGNORECASE) is not None


class CoreAPI:
    """A session bound to one running CoreHost instance.

    The control port is checked against the OS listener table and the owning
    child PID before any HTTP request is made. The authorization header is then
    sent only to that verified loopback port. A restarted core invalidates this
    object permanently; construct a new CoreAPI to authenticate again.
    """

    def __init__(self, host, *, secret=None, timeout=5.0, max_body=4 * 1024 * 1024):
        if secret is not None and not isinstance(secret, str):
            raise ValueError('secret must be a string or None')
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError('timeout must be greater than zero')
        if isinstance(max_body, bool) or not isinstance(max_body, int) or max_body <= 0:
            raise ValueError('max_body must be greater than zero')
        self.host = host
        self._secret_override = secret
        self.timeout = float(timeout)
        self.max_body = max_body
        self._lock = threading.RLock()
        self._io_lock = threading.Lock()
        self._active = None
        self._cancelled = None
        # Even an unused client must not silently adopt the next process.
        self._bound = self._key(self._identity())
        self._version_data = None
        self._expired = False

    def _identity(self):
        host = self.host
        try:
            running = bool(host.running)
            pid = host.pid if running else None
            port = host.control_port
            instance_id = host.instance_id
            host_secret = host.control_secret
            expected_version = host.expected_version
        except Exception as exc:
            raise ControllerIdentityError('无法读取自有内核身份。') from exc
        if not running or not pid or not port or not instance_id or not host_secret:
            raise ControllerUnavailable('自有内核未运行或控制信息不完整。')
        if not isinstance(expected_version, str) or not expected_version:
            raise ControllerIdentityError('缺少期望内核版本。')
        return {
            'instance_id': instance_id,
            'pid': int(pid),
            'port': int(port),
            'host_secret': host_secret,
            'expected_version': expected_version,
        }

    @staticmethod
    def _key(identity):
        return (identity['instance_id'], identity['pid'], identity['port'],
                identity['host_secret'])

    def _expire(self):
        self._expired = True
        self._version_data = None
        self._bound = None

    def _prepare(self):
        if self._expired:
            raise ControllerSessionExpired('原内核控制会话已失效，请重新认证。')
        try:
            identity = self._identity()
        except ControllerError as exc:
            if self._bound is not None:
                self._expire()
                raise ControllerSessionExpired('内核已经退出，原控制会话失效。') from exc
            raise
        key = self._key(identity)
        if key != self._bound:
            self._expire()
            raise ControllerSessionExpired('内核实例已经变化，原控制会话失效。')
        try:
            self._verify_owner(identity)
        except ControllerError:
            self._expire()
            raise
        if self._version_data is None:
            self._authenticate(identity)
        return identity

    def _verify_owner(self, identity):
        try:
            owner = core_host._loopback_listener_pid(identity['port'])
        except core_host.CoreError as exc:
            raise ControllerIdentityError('无法核验控制端口归属。') from exc
        if owner != identity['pid']:
            raise ControllerIdentityError('控制端口不属于自有内核。',
                                          expected_pid=identity['pid'], owner_pid=owner)
        again = self._identity()
        if self._key(again) != self._key(identity):
            raise ControllerIdentityError('内核身份在核验过程中发生变化。')

    def _auth_secret(self, identity):
        if self._secret_override is not None:
            return self._secret_override
        return identity['host_secret']

    def _verify_connection(self, identity, sock):
        # A listener can be replaced between the initial check and connect().
        # Validate the established server socket before sending any HTTP bytes.
        try:
            owner = core_host._loopback_connection_pid(sock, identity['port'])
            if owner != identity['pid'] or self._key(self._identity()) != self._bound:
                raise ControllerIdentityError('控制连接不属于当前内核实例。')
        except (core_host.CoreError, OSError, ControllerError) as exc:
            self._expire()
            raise ControllerIdentityError('无法确认控制连接归属，已停止发送。') from exc

    def _authenticate(self, identity):
        data = self._http_json(identity, 'GET', '/version',
                               secret=self._auth_secret(identity))
        if not isinstance(data, dict) or not isinstance(data.get('version'), str):
            raise ControllerProtocolError('控制接口版本响应格式无效。')
        if not _version_matches(data['version'], identity['expected_version']):
            self._expire()
            raise ControllerIdentityError('控制接口版本与自有内核不符。')
        self._version_data = data

    @staticmethod
    def _validate_path(path):
        if not isinstance(path, str) or not _CONTROL_PATH.fullmatch(path):
            raise ControllerError('无效的控制接口路径。')
        if path.startswith('//'):
            raise ControllerError('无效的控制接口路径。')

    def _exchange(self, identity, method, path, body, secret, timeout, reader, *, sent=None):
        self._validate_path(path)
        headers = {'Connection': 'close', 'Accept': 'application/json'}
        if secret:
            headers['Authorization'] = 'Bearer ' + secret
        if body is not None:
            headers['Content-Type'] = 'application/json'
        connection = http.client.HTTPConnection(
            '127.0.0.1', identity['port'], timeout=timeout or self.timeout)
        connection.auto_open = False
        write_attempted = False
        cancelled = threading.Event()
        with self._io_lock:
            self._active = connection
            self._cancelled = cancelled
        try:
            connection.connect()
            self._verify_connection(identity, connection.sock)
            if cancelled.is_set():
                raise ControllerCancelled('控制接口请求已取消。')
            connection.response_class = lambda sock, **kw: http.client.HTTPResponse(
                _ResponseStream(sock, cancelled), **kw)
            write_attempted = method in ('PUT', 'PATCH', 'DELETE')
            connection.request(method, path, body=body, headers=headers)
            if sent is not None:
                sent.set()
            with connection.getresponse() as response:
                if 300 <= response.status < 400:
                    raise ControllerProtocolError('控制接口返回重定向，未跟随。',
                                                  status=response.status)
                if response.status in (401, 403):
                    raise ControllerAuthError('控制接口认证失败。', status=response.status)
                if not 200 <= response.status < 300:
                    raise _controller_failure(method, path, response)
                result = reader(response)
            if cancelled.is_set():
                raise ControllerCancelled('控制接口请求已取消。')
            if self._key(self._identity()) != self._bound:
                self._expire()
                raise ControllerSessionExpired('响应来自已失效的控制会话。')
            return result
        except ControllerError:
            raise
        except (socket.timeout, TimeoutError) as exc:
            if cancelled.is_set():
                raise ControllerCancelled('控制接口请求已取消。') from exc
            raise ControllerTimeout('控制接口请求超时。', write_attempted=write_attempted) from exc
        except (OSError, http.client.HTTPException) as exc:
            if cancelled.is_set():
                raise ControllerCancelled('控制接口请求已取消。') from exc
            raise ControllerUnavailable('控制接口连接失败。') from exc
        finally:
            with self._io_lock:
                if self._active is connection:
                    self._active = None
                    self._cancelled = None
            connection.close()

    def _http_json(self, identity, method, path, body=None, *, secret=None, timeout=None):
        data = None
        if body is not None:
            try:
                data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            except (TypeError, ValueError) as exc:
                raise ControllerError('请求内容无法编码。') from exc

        def reader(response):
            raw = response.read(self.max_body + 1)
            if len(raw) > self.max_body:
                raise ControllerProtocolError('控制接口响应过大。')
            return raw

        raw = self._exchange(identity, method, path, data, secret, timeout, reader)
        if not raw:
            return None
        try:
            return json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ControllerProtocolError('控制接口响应不是有效 JSON。') from exc

    def _send(self, method, path, body=None, *, timeout=None):
        with self._lock:
            identity = self._prepare()
            return self._http_json(identity, method, path, body,
                                   secret=self._auth_secret(identity), timeout=timeout)

    def cancel(self):
        """Interrupt the current in-flight request; the session stays reusable."""
        with self._io_lock:
            connection = self._active
            if connection is not None:
                self._cancelled.set()
                sock = connection.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

    def version(self):
        with self._lock:
            self._prepare()
            return dict(self._version_data)

    def configs(self):
        data = self._send('GET', '/configs')
        if not isinstance(data, dict):
            raise ControllerProtocolError('控制接口配置响应格式无效。')
        return data

    @staticmethod
    def verify_tun(settings, policy):
        actual = settings.get('tun') or {}
        if not isinstance(actual, dict) or actual.get('enable') is not bool(policy):
            raise ControllerProtocolError('TUN 启用状态回读不一致。')
        if policy:
            if (actual.get('device') != 'RelayHarborTUN' or
                    str(actual.get('stack')).lower() != 'gvisor' or
                    actual.get('auto-route') is not True or actual.get('auto-detect-interface', False) or
                    actual.get('dns-mode') != 'disabled' or actual.get('dns-hijack') or
                    actual.get('mtu') != policy['mtu'] or
                    set(actual.get('route-address') or []) != set(policy['route-address'])):
                raise ControllerProtocolError('TUN 网卡、协议栈或接管路由回读不一致。')

    def set_tun(self, policy):
        # Native Mihomo PATCH does not replace the provider, selections or rules.
        with self._lock:
            self._send('PATCH', '/configs', {'tun': policy or {'enable': False}}, timeout=15)
            settings = self.configs()
            self.verify_tun(settings, policy)
            if (settings.get('mixed-port') != self.host.port or settings.get('allow-lan') is not False
                    or (policy and settings.get('interface-name') != self.host.tun_uplink)):
                raise ControllerProtocolError('TUN 内核端口或出口不一致。')

    def rules(self):
        data = self._send('GET', '/rules')
        if not isinstance(data, dict) or not isinstance(data.get('rules'), list):
            raise ControllerProtocolError('控制接口规则响应格式无效。')
        return data['rules']

    def proxies(self):
        data = self._send('GET', '/proxies')
        if not isinstance(data, dict) or not isinstance(data.get('proxies'), dict):
            raise ControllerProtocolError('控制接口代理响应格式无效。')
        return data['proxies']

    def groups(self):
        return {name: item for name, item in self.proxies().items()
                if isinstance(item, dict) and isinstance(item.get('all'), list)}

    def load_config(self, payload, *, force=False):
        if not isinstance(payload, (dict, str)) or not payload:
            raise ValueError('config payload must be a non-empty dict or string')
        interface = getattr(self.host, 'tun_uplink', None)
        if interface and not isinstance(payload, dict):
            raise ValueError('TUN requires a structured configuration')
        if isinstance(payload, dict):
            # Bind all reloads, including rollback, to the pre-TUN network.
            if isinstance(interface, str) and interface:
                payload = _bind_tun(payload, interface)
                policy = getattr(self.host, 'tun_policy', None)
                if isinstance(policy, dict) and policy:
                    payload['tun'] = dict(policy)
                if payload.get('rules') != ['MATCH,REJECT']:
                    payload['sniffer'] = {
                        'enable': True, 'parse-pure-ip': True,
                        'sniff': {'HTTP': {'ports': [80, 8080]},
                                  'TLS': {'ports': [443]}, 'QUIC': {'ports': [443]}}}
            # The API accepts a string containing YAML (JSON is a subset).
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        path = '/configs?force=' + ('true' if force else 'false')
        with self._lock:
            try:
                result = self._send('PUT', path, {'payload': payload})
                if interface:
                    applied = self.configs()
                    if applied.get('interface-name') != interface or applied.get('ipv6') is not True:
                        raise ControllerProtocolError('TUN 出口网卡回读不一致。')
                    if isinstance(policy, dict) and policy:
                        self.verify_tun(applied, policy)
                return result
            except ControllerTimeout as exc:
                if not exc.info.get('write_attempted'):
                    raise
                # Keep the readback serialized with the write. Mode and rules
                # alone cannot prove the complete candidate was committed.
                try:
                    self.configs()
                    self.rules()
                except ControllerError:
                    pass
                raise ControllerTimeout('配置加载超时，结果未确认，请读回核对。',
                                        uncertain=True) from exc

    def select(self, group, node):
        if not isinstance(group, str) or not group or not isinstance(node, str) or not node:
            raise ValueError('group and node must be non-empty strings')
        path = '/proxies/' + quote(group, safe='')
        with self._lock:
            try:
                self._send('PUT', path, {'name': node})
            except ControllerTimeout as exc:
                if not exc.info.get('write_attempted'):
                    raise
                # A timed-out write is reconciled before reporting failure.
                try:
                    now = self.proxies().get(group, {}).get('now')
                except Exception:
                    now = None
                if now == node:
                    return None
                raise ControllerTimeout('节点选择超时，结果未确认。',
                                        uncertain=True) from exc
        return None

    def delay(self, node, url, timeout_ms=5000):
        if not isinstance(node, str) or not node:
            raise ValueError('node must be a non-empty string')
        if not isinstance(url, str) or not re.match(r'^https?://', url, re.IGNORECASE):
            raise ValueError('url must be http(s)')
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or (
                not 1 <= timeout_ms <= 60000):
            raise ValueError('timeout_ms must be between 1 and 60000')
        path = ('/proxies/' + quote(node, safe='') + '/delay?timeout=' + str(timeout_ms)
                + '&url=' + quote(url, safe=''))
        try:
            data = self._send('GET', path, timeout=max(self.timeout, timeout_ms / 1000 + 1))
        except ControllerResponseError as exc:
            # Mihomo also returns 503 for immediate failures (e.g. a rejected CONNECT).
            if exc.info.get('status') in (408, 504):
                raise ControllerTimeout('节点延迟测试超时。',
                                        status=exc.info.get('status')) from exc
            raise
        if not isinstance(data, dict) or not isinstance(data.get('delay'), (int, float)):
            raise ControllerProtocolError('节点延迟响应格式无效。')
        return data['delay']

    def connections(self):
        data = self._send('GET', '/connections')
        if not isinstance(data, dict) or 'connections' not in data:
            raise ControllerProtocolError('控制接口连接响应格式无效。')
        items = data.get('connections')
        if items is not None and not isinstance(items, list):
            raise ControllerProtocolError('控制接口连接列表格式无效。')
        return data

    def close_connection(self, connection_id):
        if not isinstance(connection_id, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,128}',
                                                                   connection_id):
            raise ValueError('invalid connection id')
        path = '/connections/' + connection_id
        with self._lock:
            try:
                self._send('DELETE', path)
            except ControllerTimeout as exc:
                if not exc.info.get('write_attempted'):
                    raise
                try:
                    remaining = self.connections()['connections'] or []
                    gone = all(isinstance(item, dict) and item.get('id')
                               and item['id'] != connection_id for item in remaining)
                except ControllerError:
                    gone = False
                if gone:
                    return None
                raise ControllerTimeout('关闭连接超时，结果未确认。', uncertain=True) from exc
        return None

    def probe_route(self, source_port, domain, home_names, sent):
        """Return only the routing decision for one loopback HTTPS probe."""
        pattern = re.compile(
            r'^\[TCP\] 127\.0\.0\.1:' + str(int(source_port)) +
            r'(?:\([^()\r\n]*\))? --> ' + re.escape(domain) +
            r':443 (?:match [^\r\n]* )?using ([^\r\n]+)$')

        def reader(response):
            # Do not retain, log or return raw controller events.
            for _ in range(128):
                line = response.readline(4097)
                if not line or len(line) > 4096:
                    break
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if not isinstance(event, dict) or event.get('type') != 'info':
                    continue
                payload = event.get('payload')
                match = pattern.fullmatch(payload) if isinstance(payload, str) else None
                if match:
                    target = match[1]
                    if target in ('REJECT', 'REJECT-DROP'):
                        return 'reject'
                    if target == 'DIRECT':
                        return 'direct'
                    if target in home_names:
                        return 'home'
                    break
            return None

        with self._lock:
            identity = self._prepare()
            return self._exchange(identity, 'GET', '/logs?level=info', None,
                                  self._auth_secret(identity), 4, reader, sent=sent)

    def traffic(self, timeout=None):
        """Read one real-time traffic sample from the streaming endpoint."""
        with self._lock:
            identity = self._prepare()
            secret = self._auth_secret(identity)

            def reader(response):
                line = response.readline(self.max_body + 1)
                if len(line) > self.max_body:
                    raise ControllerProtocolError('控制接口流量响应过大。')
                return line

            raw = self._exchange(identity, 'GET', '/traffic', None, secret, timeout, reader)
        if not raw:
            raise ControllerProtocolError('控制接口流量响应为空。')
        try:
            data = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ControllerProtocolError('控制接口流量响应不是有效 JSON。') from exc
        if not isinstance(data, dict) or not all(
                isinstance(data.get(key), (int, float))
                for key in ('up', 'down', 'upTotal', 'downTotal')):
            raise ControllerProtocolError('控制接口流量响应格式无效。')
        return data

    def request(self, path, payload=None, *, method=None):
        """Compatibility adapter for Engine/guard-style callable controllers."""
        if not isinstance(path, str) or path == '/traffic':
            raise ValueError('invalid controller path')
        verb = (method or ('PUT' if payload is not None else 'GET')).upper()
        if verb == 'GET':
            if payload is not None:
                raise ValueError('GET does not accept a payload')
            return self._send('GET', path)
        if verb == 'PUT':
            if payload is None:
                raise ValueError('PUT requires a payload')
            if path not in ('/configs', '/configs?force=false', '/configs?force=true'):
                raise ValueError('invalid config operation')
            return self.load_config(payload, force=path.endswith('=true'))
        if verb == 'DELETE':
            if payload is not None or not re.fullmatch(
                    r'/connections/[A-Za-z0-9-]{1,128}', path):
                raise ValueError('invalid DELETE operation')
            return self.close_connection(path.rsplit('/', 1)[1])
        raise ValueError('invalid method')

    def __call__(self, path, payload=None, *, method=None):
        return self.request(path, payload, method=method)
