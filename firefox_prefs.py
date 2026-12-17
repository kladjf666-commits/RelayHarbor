"""Manage just RelayHarbor's Firefox preferences with Firefox fully closed."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile

BEGIN = '// BEGIN ResidentialHelper managed proxy'
END = '// END ResidentialHelper managed proxy'
PREFS = {
    'network.proxy.type': 1,
    'network.proxy.http': '127.0.0.1',
    'network.proxy.http_port': 18758,
    'network.proxy.ssl': '127.0.0.1',
    'network.proxy.ssl_port': 18758,
    'network.proxy.no_proxies_on': 'localhost, 127.0.0.1, ::1',
    'network.proxy.failover_direct': False,
    'network.dns.disablePrefetch': True,
    'network.dns.disablePrefetchFromHTTPS': True,
    'network.trr.mode': 5,
    'media.peerconnection.ice.proxy_only': True,
    'network.http.http3.enable': False,
}
LINE = re.compile(r'\s*user_pref\("([^"]+)",\s*(.+)\);\s*')
TRACK = Path(__file__).with_name('firefox-managed.json')


def write(path, text):
    if path.is_symlink():
        raise ValueError('symlink')
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=path.parent,
                                     delete=False) as out:
        out.write(text)
    try:
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def values(text):
    result = {}
    for line in text.splitlines():
        match = LINE.fullmatch(line)
        if match and match[1] in PREFS:
            value = json.loads(match[2])
            if type(value) is not type(PREFS[match[1]]):
                raise ValueError('unexpected preference')
            result[match[1]] = value
    return result


def render(prefs):
    return ''.join(f'user_pref("{k}", {json.dumps(v)});\n' for k,v in prefs.items())


def configure(folder, enabled):
    folder = Path(folder).resolve()
    prefs, user = folder/'prefs.js', folder/'user.js'
    if not prefs.is_file() or prefs.is_symlink() or user.is_symlink():
        raise ValueError('invalid profile')
    text = user.read_bytes().decode() if user.exists() else ''
    tracked = json.loads(TRACK.read_bytes()) if TRACK.exists() else {}
    key = str(folder)
    if BEGIN not in text and END not in text and not enabled and key not in tracked:
        return
    if text.count(BEGIN)!=text.count(END) or text.count(BEGIN)>1:
        raise ValueError('damaged preference block')
    before, marker, rest = text.partition(BEGIN)
    owned, _, after = rest.partition(END)
    if END in before or (marker and END not in rest):
        raise ValueError('damaged preference block')
    clean = before + (after[2:] if after.startswith('\r\n') else after.removeprefix('\n'))
    old = values(owned)
    original = prefs.read_bytes().decode()
    if enabled:
        backup = folder/'user.js.before-residential-helper'
        if user.exists() and not backup.exists() and not marker:
            write(backup, text)
        if key not in tracked:
            # Pre-switch releases left no snapshot. Remove only unchanged,
            # marker-owned values instead of treating them as user settings.
            tracked[key] = {k:v for k,v in values(original).items() if old.get(k)!=v}
            write(TRACK, json.dumps(tracked))
        if clean and not clean.endswith('\n'):
            clean+='\n'
        write(user, clean+BEGIN+'\n'+render(PREFS)+END+'\n')
    else:
        saved = tracked.get(key, {})
        managed = old if marker else PREFS
        keep = []
        for line in original.splitlines(keepends=True):
            match = LINE.fullmatch(line)
            if not match or match[1] not in managed or json.loads(match[2])!=managed[match[1]]:
                keep.append(line)
                continue
            if match[1] in saved:
                keep.append(render({match[1]:saved[match[1]]}))
        if ''.join(keep)!=original:
            write(prefs, ''.join(keep))
        if marker:
            write(user, clean)
        if key in tracked:
            del tracked[key]
            write(TRACK, json.dumps(tracked))


if __name__=='__main__':
    if sys.argv[1:] == ['restore']:
        for directory in json.loads(TRACK.read_bytes()) if TRACK.exists() else []:
            if (Path(directory)/'prefs.js').is_file():
                configure(directory, False)
    elif len(sys.argv)==3 and sys.argv[1] in ('on','off'):
        configure(sys.argv[2], sys.argv[1]=='on')
    else:
        raise SystemExit(2)
