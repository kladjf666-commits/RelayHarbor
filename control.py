"""Shared macOS/Windows controller. Only local Mihomo IPC, no network probes."""
import http.client, io, json, os, socket, sys, tempfile, urllib.parse
from pathlib import Path
GROUP='住宅助手 · 规则出口'
RELAY='住宅助手 · 中转'

if sys.platform=='win32':
    import ctypes
    from ctypes import wintypes
    _k32=ctypes.WinDLL('kernel32',use_last_error=True)
    _INVALID_HANDLE=ctypes.c_void_p(-1).value
    _k32.WaitNamedPipeW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD]
    _k32.WaitNamedPipeW.restype=wintypes.BOOL
    _k32.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p]
    _k32.CreateFileW.restype=ctypes.c_void_p
    _k32.ReadFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
    _k32.ReadFile.restype=wintypes.BOOL
    _k32.WriteFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
    _k32.WriteFile.restype=wintypes.BOOL
    _k32.CloseHandle.argtypes=[ctypes.c_void_p]
    _k32.CloseHandle.restype=wintypes.BOOL

    class _PipeReader(io.RawIOBase):
        # HTTPConnection closes its socket before a Connection: close response
        # body is read. Keep the pipe alive until HTTPResponse closes this reader.
        def close(self):
            if not self.closed:
                self._sock._release()
            super().close()
        def __init__(self,sock): self._sock=sock
        def readable(self): return True
        def readinto(self,b):
            n=len(b)
            if not n: return 0
            buf=(ctypes.c_char*n)()
            got=wintypes.DWORD(0)
            ok=_k32.ReadFile(self._sock._h,buf,n,ctypes.byref(got),None)
            if not ok:
                err=ctypes.get_last_error()
                if err in (109,232): return 0
                raise OSError(err,'ReadFile failed')
            count=got.value
            b[:count]=buf.raw[:count]
            return count

    class _NamedPipeSocket:
        def __init__(self,path):
            for _ in range(5):
                h=_k32.CreateFileW(path,0xC0000000,0,None,3,0,None)
                if h and h!=_INVALID_HANDLE:
                    self._h=h
                    self._refs=1
                    return
                err=ctypes.get_last_error()
                if err!=231 or not _k32.WaitNamedPipeW(path,1000):
                    raise OSError(err,'Cannot open named pipe')
            raise OSError(231,'Named pipe busy')
        def sendall(self,data):
            view=memoryview(data).tobytes()
            total=0
            while total<len(view):
                chunk=view[total:]
                written=wintypes.DWORD(0)
                if not _k32.WriteFile(self._h,chunk,len(chunk),ctypes.byref(written),None):
                    raise OSError(ctypes.get_last_error(),'WriteFile failed')
                if written.value==0: raise OSError('Short write on named pipe')
                total+=written.value
        def makefile(self,mode='rb',buffering=-1):
            self._refs+=1
            return io.BufferedReader(_PipeReader(self))
        def close(self):
            self._release()
        def _release(self):
            self._refs-=1
            if self._refs==0 and self._h:
                _k32.CloseHandle(self._h)
                self._h=None

    def _win_pipes():
        found=[]
        try:
            for name in sorted(os.listdir('\\\\.\\pipe\\')):
                if name.lower().startswith('verge-mihomo'):
                    found.append('\\\\.\\pipe\\'+name)
        except OSError:
            pass
        if r'\\.\pipe\verge-mihomo' not in found:
            found.append(r'\\.\pipe\verge-mihomo')
        return found

class Local(http.client.HTTPConnection):
    def connect(self):
        if sys.platform=='win32':
            last=None
            for pipe in _win_pipes():
                try:
                    self.sock=_NamedPipeSocket(pipe)
                    return
                except OSError as e:
                    last=e
            if isinstance(last,OSError) and last.errno in (2,3): raise FileNotFoundError()
            raise last or OSError('Cannot open verge-mihomo pipe')
        secure=Path('/var/run/clash-verge-service/users')/str(os.getuid())/'verge-mihomo.sock'
        path=secure if secure.is_socket() else Path(tempfile.gettempdir())/'verge-mihomo.sock'
        if not path.exists(): raise FileNotFoundError()
        if not path.is_socket() or path.stat().st_uid!=os.getuid(): raise ValueError()
        self.sock=socket.socket(socket.AF_UNIX)
        self.sock.settimeout(1)
        self.sock.connect(str(path))
def call(path, choice=None):
    c=Local('localhost')
    try:
        if choice is None: c.request('GET',path,headers={'Connection':'close'})
        else: c.request('PUT',path,json.dumps({'name':choice}).encode(),{'Content-Type':'application/json','Connection':'close'})
        resp=c.getresponse()
        if resp.status not in (200,204): raise ValueError()
        with resp:
            return json.loads(resp.read()) if choice is None else None
    finally: c.close()

FRONT='住宅助手 · 全局前置'
GLOBAL='GLOBAL'

def path(name):
    return '/proxies/'+urllib.parse.quote(name,safe='')

def group(name):
    data=call(path(name))
    if data['now'] not in data['all']: raise ValueError('invalid selector')
    return data

def mode():
    return call('/configs')['mode'].lower()

def select(action):
    """Only explicit toggles write selectors. Reading status never changes Clash."""
    current=mode()
    if current not in ('rule','global'): return 'mode'
    rule=group(GROUP)
    primary,relay=rule['all']
    if relay!=RELAY: raise ValueError('unexpected exit selector')
    if action=='read' and current=='rule':
        return 'on' if rule['now']==RELAY else 'off'
    glob=group(GLOBAL)
    original=glob['now']
    wrapped=original in (GROUP,RELAY)
    if action=='read':
        return 'global_on' if rule['now']==RELAY and wrapped else 'global_off'
    if action not in ('on','off'): raise ValueError('unknown action')

    # Arm both routes once so changing modes works even after the GUI quits.
    # GLOBAL has its own selector. Never overwrite a user's new manual choice on off.
    front=group(FRONT)
    undo=[]
    def choose(name,data,target):
        if data['now']==target: return
        if target not in data['all']: raise ValueError('unavailable node')
        undo.append((name,target,data['now']))
        call(path(name),target)
        if group(name)['now']!=target: raise ValueError('switch failed')
    try:
        if action=='on':
            if not wrapped and original!=FRONT:
                choose(FRONT,front,original)
            choose(GROUP,rule,RELAY)
            choose(GLOBAL,glob,GROUP)
        else:
            if wrapped:
                prior=front['now']
                choose(GLOBAL,glob,prior if prior in glob['all'] else primary)
            choose(GROUP,rule,primary)
        return select('read')
    except Exception:
        for name,target,old in reversed(undo):
            try:
                if group(name)['now']==target: call(path(name),old)
            except Exception:
                pass
        raise

def upstream():
    state=select('read')
    if state=='on': return 18760
    if state=='global_on':
        # A fresh GLOBAL often starts at DIRECT. Remember it for restoration
        # but use the subscription's proxy as the first hop in that case.
        return 18760 if group(FRONT)['now'] in ('DIRECT','REJECT') else 18763
    raise ValueError('residential exit inactive')

def mixed_port():
    port=int(call('/configs')['mixed-port'])
    if not 1<=port<=65535 or port in (18758,18760,18762,18763):
        raise ValueError('invalid mixed port')
    return port

if __name__=='__main__':
    try: print(select(sys.argv[1]))
    except Exception: print('missing')
