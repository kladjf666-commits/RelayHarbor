"""Opt-in browser proxy and independent subscription observer."""
import asyncio, contextlib, urllib.parse, re, runpy, sys, os
from types import SimpleNamespace
HOST='127.0.0.1'
from pathlib import Path
MODE=Path(__file__).with_name('browser-mode')
browser_streams={}
protected_routes={}
policy_versions={}

def generation(path=None):
    try:
        s=(path if path is not None else MODE.parent/'browser-route.json').stat()
        return (s.st_ino,s.st_size,s.st_mtime_ns)
    except OSError:
        return None

# python -I does not add the script directory to sys.path.
# Source tests use the repository layout. The installed switch.py is self-contained.
modules=MODE.parent.parent/'shared' if Path(__file__).name=='gateway.py' else MODE.parent
controller=runpy.run_path(str(modules/'control.py'))
proxy=SimpleNamespace(**runpy.run_path(str(modules/'browser_proxy.py')))

def browser_mode():
    try: value=MODE.read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError): return 'blocked'
    # Old strict/auto referred to a different, Clash-dependent policy.
    if value in ('strict','auto','off'): return 'off'
    return 'strict-clash' if value in ('home-strict','home-auto','strict-clash') else 'blocked'

async def watch_mode():
    while True:
        await asyncio.sleep(.1)
        if not browser_streams: continue
        current=browser_mode()
        stamp=generation()
        policy_stamp=generation(MODE)
        for stream, mode in tuple(browser_streams.items()):
            if (mode!=current or (stream in policy_versions and policy_versions[stream]!=policy_stamp)
                    or (stream in protected_routes and protected_routes[stream]!=stamp)):
                stream.transport.abort()

async def guard_route():
    while True:
        await asyncio.sleep(1)
        if not protected_routes or browser_mode()!='strict-clash': continue
        checking=tuple(protected_routes)
        try:
            await asyncio.wait_for(asyncio.to_thread(proxy.route,controller),3)
        except Exception:
            if browser_mode()=='strict-clash':
                for stream in checking:
                    if stream in protected_routes: stream.transport.abort()

async def watch_subscription():
    """Rebuild on local Verge file changes only while the user opted in."""
    config=controller['CONFIG']
    previous=None
    while True:
        try:
            protected=browser_mode()=='strict-clash'
            if not (controller['preference']() or protected or
                    (controller['RUNTIME']/'browser-route.json').exists()):
                previous=None
            else:
                stat=config.stat()
                version=(stat.st_mtime_ns,stat.st_size,stat.st_ino,protected)
                if version!=previous:
                    # Verge writes the YAML before replacing the live core.
                    # Debounce, then check again in case the first read still
                    # observed the previous subscription.
                    for delay in (1,3,6):
                        await asyncio.sleep(delay)
                        if config.stat().st_mtime_ns!=version[0] or (browser_mode()=='strict-clash')!=protected:
                            break
                        try:
                            result=await asyncio.to_thread(controller['select'],'refresh')
                            if result in ('legacy','mode','unsupported'): break
                        except Exception:
                            continue  # Local control endpoint may be restarting.
                    previous=version
        except OSError:
            previous=None
        await asyncio.sleep(1)

async def pump(r,w):
    while True:
        data=await r.read(65536)
        if not data:
            if w.can_write_eof(): w.write_eof()
            return
        w.write(data)
        await w.drain()

def target(hdr):
    # Never pass proxy credentials to origins.
    lines=hdr[:-4].split(b'\r\n')
    method,uri,version=lines[0].decode('ascii').split(' ')
    tunnel=method=='CONNECT'
    parsed=urllib.parse.urlsplit(('//' if tunnel else '')+uri)
    if not parsed.hostname or parsed.username is not None or parsed.password is not None: raise ValueError()
    if not tunnel and parsed.scheme!='http': raise ValueError()
    if tunnel and not parsed.port: raise ValueError()
    if not tunnel:
        path=urllib.parse.urlunsplit(('','',parsed.path or '/',parsed.query,''))
        first=(method+' '+path+' '+version).encode('ascii')
        clean=[]
        for line in lines[1:]:
            name,sep,_=line.partition(b':')
            if not sep or not re.fullmatch(rb'[A-Za-z0-9_-]+',name): raise ValueError()
            if name.lower() not in (b'proxy-authorization',b'proxy-connection',b'connection',b'host'):
                clean.append(line)
        hdr=b'\r\n'.join([first,b'Host: '+parsed.netloc.encode('ascii')]+clean+[b'Connection: close',b'',b''])
    return parsed.hostname,parsed.port or 80,None if tunnel else hdr

async def serve(r,w):
    other=None
    sent=False
    tasks=[]
    try:
        hdr=await asyncio.wait_for(r.readuntil(b'\r\n\r\n'),40)
        if not re.match(rb'^(CONNECT [^ ]+|[A-Z]+ http://[^ ]+) HTTP/1\.[01]\r\n',hdr):raise ValueError()
        policy_versions[w]=generation(MODE)
        mode=browser_mode()
        if mode=='blocked': raise ValueError('unknown browser policy')
        browser_streams[w]=mode
        if mode=='off':
            # An already running browser retains its proxy flags until exit.
            # Let Clash answer CONNECT itself. Never fall back to public direct.
            port=await asyncio.to_thread(controller['mixed_port'])
            rr,other=await asyncio.wait_for(asyncio.open_connection(HOST,port),5)
            hdr=re.sub(rb'(?im)^proxy-authorization:[^\r\n]*\r\n',b'',hdr)
        else:
            protected_routes[w]=generation()
            host,port,hdr=target(hdr)
            rr,other=await asyncio.wait_for(proxy.tunnel(controller,host,port),22)
            if generation()!=protected_routes[w]: raise ValueError('route changed')
        if w.is_closing() or browser_mode()!=mode or policy_versions[w]!=generation(MODE): raise ValueError('mode changed')
        if hdr is None:
            w.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            await w.drain()
        else:
            other.write(hdr)
            await other.drain()
        sent=True
        tasks=[asyncio.create_task(pump(r,other)),asyncio.create_task(pump(rr,w))]
        done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
        if tasks[1] not in done:
            await asyncio.wait_for(tasks[1],60)
    except Exception:
        if not sent:
            with contextlib.suppress(Exception):
                w.write(b'HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
                await w.drain()
    finally:
        for task in tasks: task.cancel()
        if tasks: await asyncio.gather(*tasks,return_exceptions=True)
        policy_versions.pop(w,None)
        protected_routes.pop(w,None)
        browser_streams.pop(w,None)
        if other: other.close()
        w.close()

async def main():
    await asyncio.gather(watch_mode(),guard_route(),watch_subscription(),browser_listener())

@contextlib.contextmanager
def listener_state(value):
    if sys.platform=='win32':
        import errno, msvcrt
        # Same per-user runtime as MainForm. Lock byte 0 before binding.
        # Bytes 1 and 2 are live signals, never persistent readiness flags.
        path=MODE.parent/'gateway.lock'
        with os.fdopen(os.open(path,os.O_RDWR|os.O_CREAT|os.O_BINARY,0o600),'r+b',buffering=0) as lease:
            try:
                msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
            except OSError as exc:
                if exc.errno not in (errno.EACCES,errno.EAGAIN,errno.EDEADLK): raise
                yield None  # Another instance owns the listener and the record.
                return
            if os.fstat(lease.fileno()).st_size<3:
                lease.seek(1)
                lease.write(b'\0\0')
            def publish(state):
                if state in (b'ready',b'conflict'):
                    lease.seek(1 if state==b'ready' else 2)
                    msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
            publish(value)
            yield publish
        return
    # macOS reads this lease without probing the port or talking to a stranger.
    # A crashed process releases its lock, so stale text never means ready.
    if sys.platform!='darwin':
        yield
        return
    import fcntl
    with os.fdopen(os.open(MODE.parent/'gateway.lock',
                           os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),'r+b') as lease:
        fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
        lease.truncate(0)
        lease.write(value)
        lease.flush()
        yield

async def windows_browser_listener(port):
    import errno, socket
    with listener_state(None) as publish:
        if publish is None: return
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
            try:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                sock.bind((HOST,port))
                browsers=await asyncio.start_server(serve,sock=sock)
            except OSError as exc:
                # Exclusive binds can report WSAEACCES for a collision.
                if exc.errno!=errno.EADDRINUSE and getattr(exc,'winerror',None) not in (10048,10013):
                    raise
            else:
                async with browsers:
                    publish(b'ready')
                    await browsers.serve_forever()
                return
        publish(b'conflict')
        await asyncio.Future()

async def browser_listener(port=18758):
    if sys.platform=='win32':
        # An inaccessible lease or socket must not stop subscription refresh.
        with contextlib.suppress(OSError):
            await windows_browser_listener(port)
        return
    try:
        browsers=await asyncio.start_server(serve,HOST,port)
    except OSError as exc:
        # Keep subscription refresh running, but never advertise a foreign listener.
        if sys.platform!='darwin': return
        import errno
        with listener_state(b'conflict' if exc.errno==errno.EADDRINUSE else b'offline'):
            await asyncio.Future()
    else:
        async with browsers:
            with listener_state(b'ready'):
                await browsers.serve_forever()

if __name__=='__main__':
    asyncio.run(main())
