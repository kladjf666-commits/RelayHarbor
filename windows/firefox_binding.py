"""Reversible Firefox user.js overlay. Never edit a running profile."""
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import re
import stat
import tempfile

START = b'// RelayHarbor v2 Firefox proxy BEGIN'
END = b'// RelayHarbor v2 Firefox proxy END'
LINE = re.compile(rb'\s*user_pref\("([^"]+)",\s*(.*)\);\s*')


class ProfileError(Exception):
    pass


def preferences(port):
    return {
        'network.proxy.type': 1,
        'network.proxy.http': '127.0.0.1', 'network.proxy.http_port': port,
        'network.proxy.ssl': '127.0.0.1', 'network.proxy.ssl_port': port,
        'network.proxy.share_proxy_settings': False,
        'network.proxy.socks': '', 'network.proxy.socks_port': 0,
        'network.proxy.no_proxies_on': '', 'network.proxy.failover_direct': False,
        'network.proxy.allow_hijacking_localhost': True,
        'network.dns.disablePrefetch': True, 'network.dns.disablePrefetchFromHTTPS': True,
        'network.trr.mode': 5, 'network.http.http3.enable': False,
        'media.peerconnection.ice.proxy_only': True,
    }


def block(port):
    return b'\n'.join([START] + [f'user_pref("{k}", {json.dumps(v)});'.encode('ascii')
                       for k,v in preferences(port).items()] + [END,b''])


def files(directory):
    folder = Path(directory)
    if (not folder.is_absolute() or str(folder).startswith('\\\\') or
            not folder.is_dir() or folder.is_symlink()):
        raise ProfileError('请选择本机 Firefox 的个人配置目录。')
    folder = folder.resolve(strict=True)
    prefs, user, lock = [folder/name for name in ('prefs.js','user.js','parent.lock')]
    if not prefs.is_file() or any(p.is_symlink() or (p.exists() and
            (not p.is_file() or getattr(p.stat(),'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))
            for p in (prefs,user,lock)):
        raise ProfileError('配置目录无效，请选择包含 prefs.js 的实际目录。')
    info = folder.stat()
    return prefs, user, lock, [info.st_dev, info.st_ino]


@contextmanager
def exclusive(path):
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.CreateFileW.restype=ctypes.c_void_p
    existed=path.exists()
    handle=api.CreateFileW(str(path),0xC0000000,0,None,4,0x80,None)
    if handle==ctypes.c_void_p(-1).value:
        raise ProfileError('请先完全退出使用该配置的 Firefox，再重试。')
    try:
        yield
    finally:
        api.CloseHandle(ctypes.c_void_p(handle))
        if not existed:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def write(path,data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as fp:
        temp=Path(fp.name)
        fp.write(data)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def matches(record):
    try:
        _, user, _, identity=files(record['directory'])
        return identity==record['identity'] and user.read_bytes().endswith(block(record['port']))
    except (OSError,ProfileError):
        return False


def restore_prefs(text,record):
    keys=preferences(record['port'])
    out=[]
    present=set()
    for line in text.splitlines(keepends=True):
        m=LINE.fullmatch(line)
        key=m[1].decode('utf8') if m else None
        if key in keys:
            present.add(key)
        if key in keys and m[2]==json.dumps(keys[key]).encode('ascii'):
            if key in record['original']:
                out.append(record['original'][key].encode('utf8'))
        else:
            out.append(line)
    # Firefox omits default-valued prefs (e.g. an empty SOCKS host) when
    # rewriting prefs.js. Restore only missing keys that existed at bind time.
    for key, line in record['original'].items():
        if key in keys and key not in present:
            if out and not out[-1].endswith((b'\n', b'\r')):
                out.append(b'\n')
            out.append(line.encode('utf8'))
    return b''.join(out)


@contextmanager
def change(record, install, *, lock_profile=None):
    prefs,user,lock,identity=files(record['directory'])
    with (lock_profile or exclusive)(lock):
        before=prefs.read_bytes()
        content=user.read_bytes() if user.exists() else None
        data=content or b''
        if install:
            if START in data or END in data or b'ResidentialHelper managed proxy' in data:
                raise ProfileError('此配置已有代理管理记录，请先在原助手恢复设置。')
            record.update(directory=str(user.parent),identity=identity,original={},
                          created=content is None, separator=bool(data and not data.endswith(b'\n')))
            for line in before.splitlines(keepends=True):
                m=LINE.fullmatch(line)
                if m and m[1].decode('utf8') in preferences(record['port']):
                    record['original'][m[1].decode('utf8')]=line.decode('utf8')
            new_user=data+(b'\n' if record['separator'] else b'')+block(record['port'])
            new_prefs=before
        else:
            fragment=(b'\n' if record['separator'] else b'')+block(record['port'])
            if (identity!=record['identity'] or data.count(fragment)!=1 or
                    data.count(START)!=1 or data.count(END)!=1):
                raise ProfileError('配置目录或受管段已变化，为避免覆盖修改，已停止恢复。')
            new_user=data.replace(fragment,b'',1)
            if not new_user and record['created']:
                new_user=None
            new_prefs=restore_prefs(before,record)
        try:
            if new_prefs!=before:
                write(prefs,new_prefs)
            write(user,new_user)
            yield
        except BaseException:
            if (user.read_bytes() if user.exists() else None)==new_user:
                write(user,content)
            if new_prefs!=before and prefs.read_bytes()==new_prefs:
                write(prefs,before)
            raise
