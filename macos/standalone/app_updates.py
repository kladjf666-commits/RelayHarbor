"""GitHub Releases discovery. Only the backend command thread publishes results."""
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import ssl
import tempfile
import threading
import time

import dashboard

HOST = 'api.github.com'
PATH = '/repos/kladjf666-commits/RelayHarbor/releases?per_page=100'
LIMIT = 2 * 1024 * 1024
DAY, RETRY = 86400, 3600


def version(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,8}(?:\.[0-9]{1,8}){1,3}', value):
        return tuple(map(int, value.split('.'))) + (0,) * (3 - value.count('.'))
    return ()


def latest(raw):
    releases = json.loads(raw)
    if not isinstance(releases, list):
        raise ValueError('Invalid GitHub release list')
    best = ''
    for release in releases:
        if not isinstance(release, dict) or release.get('draft') is not False or release.get('prerelease') is not False:
            continue
        tag = release.get('tag_name')
        if isinstance(tag, str) and tag.startswith('mac-') and version(tag[4:]) > version(best):
            best = tag[4:]
    if not best:
        raise ValueError('No stable Mac release')
    return best


def fetch(core):
    # Direct HTTPS ignores environment/system proxies. An online check always
    # uses the identity-checked mixed port, including manual and TUN sessions.
    if core is None:
        conn = http.client.HTTPSConnection(HOST, timeout=8, context=ssl.create_default_context())
    else:
        if not core.running or not core.port:
            raise ConnectionError
        conn = dashboard.VerifiedTunnel(core, HOST)
    try:
        conn.request('GET', PATH, headers={'Host': HOST, 'User-Agent': 'RelayHarbor-macOS',
            'Accept': 'application/vnd.github+json', 'Accept-Encoding': 'identity',
            'Cache-Control': 'no-cache', 'Connection': 'close'})
        with conn.getresponse() as response:
            if response.status != 200 or response.getheader('Content-Encoding', 'identity') != 'identity':
                raise ConnectionError
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise ValueError('Oversize release list')
            return latest(raw)
    finally:
        conn.close()


class Updates:
    def __init__(self, root, allowed):
        self.allowed = allowed
        self.path = root / 'mac-updates.plist'
        self.jobs = {}
        self.release = ''
        self.checked = self.success = 0
        self.succeeded = False
        self.current = ''
        try:
            info = Path(__file__).resolve().parents[1] / 'Info.plist'
            self.current = plistlib.loads(info.read_bytes())['CFBundleShortVersionString']
            if self.allowed and self.path.is_file() and self.path.stat().st_size < 4096:
                data = plistlib.loads(self.path.read_bytes())
                if version(data.get('release')):
                    self.release = data['release']
                for name in ('checked', 'success'):
                    value = data.get(name)
                    if type(value) is int and 0 < value <= time.time():
                        setattr(self, name, value)
        except (OSError, KeyError, AttributeError, ValueError, plistlib.InvalidFileException):
            pass
        self.allowed = self.allowed and bool(version(self.current))

    def save(self):
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                plistlib.dump(dict(release=self.release, checked=self.checked, success=self.success), f)
            os.replace(f.name, self.path)
        except OSError:
            pass  # A cache write must never affect the proxy.

    def begin(self, core=None, *, paired=False):
        if not self.allowed:
            return
        if not paired:
            self.jobs.clear()
            self.succeeded = False
        result = []
        def check():
            try:
                result.append(fetch(core))
            except Exception:
                result.append('')
        worker = threading.Thread(target=check, name='mac-update', daemon=True)
        self.jobs['proxy' if core else 'direct'] = (worker, result)
        worker.start()

    def cancel(self, *, proxy_only=False):
        if proxy_only:
            self.jobs.pop('proxy', None)
        else:
            self.jobs.clear()

    def tick(self, core, automatic):
        if not self.allowed:
            return
        now = int(time.time())
        for key, (worker, result) in list(self.jobs.items()):
            if worker.is_alive():
                continue
            del self.jobs[key]
            self.checked = now
            if result[0]:
                if not self.succeeded or version(result[0]) > version(self.release):
                    self.release = result[0]
                self.succeeded = True
            if self.succeeded:
                self.success = now
            self.save()
        if automatic and not self.jobs and (now < self.checked or now >= self.due):
            self.begin(core)

    @property
    def due(self):
        return self.checked + (DAY if self.checked == self.success else RETRY)

    def view(self):
        return dict(checking=bool(self.jobs), checked=self.checked, failed=self.checked > self.success,
                    due=self.due if self.allowed else 0,
                    available=self.release if version(self.release) > version(self.current) else '')
