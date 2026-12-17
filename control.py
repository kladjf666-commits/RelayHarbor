"""Read or select one local Mihomo group. No external HTTP connections."""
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
            return io.BufferedReader(_PipeReader(self))
        def close(self):
            if getattr(self,'_h',None):
                _k32.CloseHandle(self._h)
                self._h=None

    def _win_pipes():
        found=[]
        try:
            for name in sorted(os.listdir(r'\\.\pipe\\')):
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
            raise last or OSError('Cannot open verge-mihomo pipe')
        secure=Path('/var/run/clash-verge-service/users')/str(os.getuid())/'verge-mihomo.sock'
        path=secure if secure.is_socket() else Path(tempfile.gettempdir())/'verge-mihomo.sock'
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
        return json.loads(resp.read()) if choice is None else None
    finally: c.close()
def select(action):
    path='/proxies/'+urllib.parse.quote(GROUP)
    data=call(path)
    upstream,relay=data['all']
    if relay!=RELAY or data['now'] not in data['all']: raise ValueError()
    mode=call('/configs')['mode'].lower()
    if mode not in ('rule','global'): return 'mode'
    if mode=='global':
        gpath='/proxies/GLOBAL'
        gdata=call(gpath)
        if GROUP not in gdata['all'] or upstream not in gdata['all']: raise ValueError()
        if action=='on':
            call(path,relay)
            call(gpath,GROUP)
            if call(path)['now']!=relay or call(gpath)['now']!=GROUP: raise ValueError()
            return 'on'
        if action=='off':
            call(path,upstream)
            if gdata['now'] in (GROUP,RELAY):
                call(gpath,upstream)
            if call(path)['now']!=upstream or call(gpath)['now'] in (GROUP,RELAY): raise ValueError()
            return 'off'
        return 'on' if (data['now']==relay and gdata['now'] in (GROUP,RELAY)) else 'off'
    if action in ('on','off'):
        name=relay if action=='on' else upstream
        call(path,name)
        if call(path)['now']!=name: raise ValueError()
        return action
    return 'on' if data['now']==relay else 'off'
if __name__=='__main__':
    try: print(select(sys.argv[1]))
    except Exception: print('missing')
