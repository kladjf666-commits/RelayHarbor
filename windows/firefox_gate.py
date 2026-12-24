"""Standalone Firefox strict HTTP/CONNECT gateway and targeted flow cleanup.

The gateway reuses the legacy StrictIngress and shared browser_proxy verifier.
It is a local loopback proxy in front of one Mihomo HTTP listener authorized
by a random name, port and secret. When authorization or profile binding is
invalid the gate rejects instead of falling back to the mixed port.
"""
import asyncio
import copy
from pathlib import Path
import re
import sys
import threading
import time
import urllib.parse

HERE = Path(__file__).resolve().parent
for _candidate in (HERE, HERE.parent / 'shared'):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.append(str(_candidate))

import browser_proxy
import strict


class FirefoxGate:
    """Thread-owned asyncio StrictIngress with synchronous standalone API."""

    def __init__(self):
        self._lock = threading.RLock()
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._thread_main,
                                        name='RelayHarbor.FirefoxGate',
                                        daemon=True)
        self._thread.start()
        if not self._ready.wait(3):
            raise RuntimeError('Firefox 入口线程未能启动。')
        self._ingress = None
        self._port = 0

    def _thread_main(self):
        asyncio.set_event_loop(self._loop)
        self._loop.call_soon(self._ready.set)
        self._loop.run_forever()
        self._loop.close()

    def _wait(self, coro, timeout=6.0):
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout)

    @staticmethod
    def _unavailable_call(*_args, **_kwargs):
        raise browser_proxy.Blocked()

    def start(self, port=0):
        with self._lock:
            if not self._thread.is_alive():
                raise RuntimeError('Firefox 入口线程已停止。')
            if self._ingress is not None:
                if port and port != self._port:
                    raise ValueError('Firefox 入口已使用其他端口。')
                return self._port
            ingress = strict.StrictIngress({'call': self._unavailable_call})
            actual = self._wait(ingress.listen(port), 6.0)
            self._ingress = ingress
            self._port = actual
            return actual

    @property
    def running(self):
        return self._ingress is not None

    @property
    def port(self):
        return self._port if self._ingress is not None else 0

    @property
    def pinned(self):
        ingress = self._ingress
        return ingress.pinned if ingress is not None else None

    @property
    def last_verified(self):
        ingress = self._ingress
        return ingress.last_verified if ingress is not None else None

    @property
    def rejected(self):
        ingress = self._ingress
        return ingress.rejected if ingress is not None else 0

    async def _revoke_async(self, ingress):
        ingress.revoke()

    def revoke(self):
        with self._lock:
            ingress = self._ingress
            if ingress is None:
                return
            with_ingress(ingress)['pinned_entry'] = None
            try:
                self._wait(self._revoke_async(ingress), 2.5)
            except Exception:
                try:
                    ingress.revoke()
                except Exception:
                    pass

    def arm(self, entry, call, tag_pattern):
        with self._lock:
            ingress = self._ingress
            if ingress is None:
                raise browser_proxy.Blocked('Firefox 入口未监听。')
            controller = ingress.controller
            controller['call'] = call
            controller['pinned_entry'] = copy.deepcopy(entry)
            controller['TAG_PATTERN'] = tag_pattern
            controller['preference'] = lambda: None
            try:
                self._wait(ingress.arm(copy.deepcopy(entry)), 10.0)
            except Exception:
                controller['pinned_entry'] = None
                try:
                    self._wait(self._revoke_async(ingress), 2.0)
                except Exception:
                    try:
                        ingress.revoke()
                    except Exception:
                        pass
                raise

    async def _close_ingress_async(self, ingress):
        await ingress.close()

    def stop_ingress(self):
        with self._lock:
            ingress = self._ingress
            self._ingress = None
            self._port = 0
            if ingress is None:
                return
            with_ingress(ingress)['pinned_entry'] = None
            try:
                self._wait(self._close_ingress_async(ingress), 6.0)
            except Exception:
                try:
                    self._loop.call_soon_threadsafe(ingress.revoke)
                except Exception:
                    pass

    def close(self):
        self.stop_ingress()
        with self._lock:
            loop = self._loop
            thread = self._thread
        if loop is not None and thread is not None and thread.is_alive():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
            thread.join(timeout=3.0)


def with_ingress(ingress):
    return ingress.controller


class CleanupError(Exception):
    pass


def verify_context(ctx):
    if not isinstance(ctx, dict):
        return False
    controller = {
        'call': ctx.get('call'),
        'pinned_entry': ctx.get('entry'),
        'TAG_PATTERN': ctx.get('tag_pattern'),
        'preference': lambda: None,
    }
    try:
        actual = browser_proxy.route(controller)
    except Exception:
        return False
    return actual == ctx.get('entry')


def make_control_call(host, api, binding_ok=None):
    """Adapt the standalone CoreAPI object to legacy browser_proxy's call()."""
    def call(path, method='GET'):
        if method != 'GET' or not isinstance(path, str):
            raise browser_proxy.Blocked()
        if path == '/configs':
            if binding_ok is not None and not binding_ok():
                raise browser_proxy.Blocked()
            return api.configs()
        if path == '/connections':
            return api.connections()
        if path == '/rules':
            return {'rules': api.rules()}
        if path == '/proxies':
            return {'proxies': api.proxies()}
        if path.startswith('/proxies/'):
            tag = urllib.parse.unquote(path[len('/proxies/'):])
            send = getattr(api, '_send', None)
            if callable(send):
                return send('GET', path)
            proxies = api.proxies()
            item = proxies.get(tag) if isinstance(proxies, dict) else None
            if isinstance(item, dict) and item.get('dialer-proxy'):
                return copy.deepcopy(item)
            payload = getattr(api, 'payload', None)
            if isinstance(payload, dict):
                for node in payload.get('proxies') or []:
                    if isinstance(node, dict) and node.get('name') == tag:
                        return copy.deepcopy(node)
            if isinstance(item, dict):
                return copy.deepcopy(item)
            raise browser_proxy.Blocked()
        raise browser_proxy.Blocked()
    return call


def _connection_items(api):
    fn = getattr(api, 'connections', None)
    if not callable(fn):
        raise CleanupError('控制器不支持连接列表，无法确认已清除受保护连接。')
    try:
        data = fn()
    except Exception:
        raise CleanupError('无法读取内核连接列表，不能确认已清除受保护连接。') from None
    # Mihomo encodes an empty slice as null. A missing field is a protocol error.
    if (not isinstance(data, dict) or 'connections' not in data or
            (data['connections'] is not None and not isinstance(data['connections'], list))):
        raise CleanupError('内核连接列表格式无效，不能确认已清除受保护连接。')
    return data.get('connections') or []


def _matches(item, process_paths, firefox_entries, chain_prefix='__rh_home_'):
    if not isinstance(item, dict):
        return False
    meta = item.get('metadata') or {}
    if not isinstance(meta, dict):
        return False
    path = str(meta.get('processPath') or '').replace('/', '\\').casefold()
    if path and path in process_paths:
        return True
    inbound_name = meta.get('inboundName')
    inbound_port = meta.get('inboundPort')
    for entry in firefox_entries:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get('name'), str) and inbound_name == entry['name']:
            return True
        if (entry.get('port') is not None and str(inbound_port) == str(entry['port'])
                and isinstance(inbound_name, str)
                and inbound_name.startswith('RelayHarbor-')):
            return True
    chains = item.get('chains')
    if chain_prefix and isinstance(chains, list):
        for name in chains:
            if isinstance(name, str) and name.startswith(chain_prefix):
                return True
    return False


def close_connections(api, process_paths=(), firefox_entries=()):
    """Close only identifiable affected connections, trying every target."""
    wanted = {str(p).replace('/', '\\').casefold() for p in process_paths if p}
    entries = [e for e in (firefox_entries or ()) if isinstance(e, dict)]
    # Global residential traffic can carry a home chain without an app binding.
    items = _connection_items(api)
    selected = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if _matches(item, wanted, entries):
            selected.append(item)
    close = getattr(api, 'close_connection', None)
    if selected and not callable(close):
        raise CleanupError('控制器不支持单独关闭连接，无法确认已清除受保护连接。')
    attempted = closed = failed = 0
    for item in selected:
        cid = item.get('id')
        if not isinstance(cid, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,128}', cid):
            failed += 1
            attempted += 1
            continue
        attempted += 1
        try:
            close(cid)
            closed += 1
        except Exception:
            failed += 1
    remaining = 0
    for item in _connection_items(api):
        if not isinstance(item, dict):
            continue
        if _matches(item, wanted, entries):
            remaining += 1
    if remaining:
        raise CleanupError('部分受保护连接未能关闭，保护状态无法确认。')
    return {'enumerated': len(items), 'targets': len(selected),
            'attempted': attempted, 'closed': closed, 'failed': failed}
