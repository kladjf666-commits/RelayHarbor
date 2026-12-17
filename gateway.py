"""Separate the browser compatibility port from the residential outbound."""
import asyncio, contextlib, os, ssl, sys, time, urllib.parse, re
HOST='127.0.0.1'
from pathlib import Path
import base64, json
FRONT=7897
UPSTREAM=18760
MODE=Path(__file__).with_name('browser-mode')
browser_streams=set()
def strict():
    try: return MODE.read_text(encoding='utf-8').strip()!='auto'
    except OSError: return True

async def watch_mode():
    global next_check
    previous=strict()
    while True:
        await asyncio.sleep(.2)
        current=strict()
        if previous!=current:
            previous=current
            next_check=0
            for stream in tuple(browser_streams): stream.transport.abort()

import runpy
selector=runpy.run_path(str(Path(__file__).with_name("control.py")))["select"]
allowed_until=0
async def active():
    global allowed_until
    if time.monotonic()<allowed_until: return True
    if await asyncio.to_thread(selector,'read')!='on': return False
    allowed_until=time.monotonic()+0.75
    return True
if sys.platform=='win32':
    NODE=Path(os.environ.get('APPDATA',''))/"io.github.clash-verge-rev.clash-verge-rev/oregon-private/node.yaml"
else:
    NODE=Path.home()/"Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/oregon-private/node.yaml"

def tls_context():
    if sys.platform=='win32': return ssl.create_default_context()
    return ssl.create_default_context(cafile='/etc/ssl/cert.pem')

lock=None
next_check=0
online=True

async def local(port):
    return await asyncio.wait_for(asyncio.open_connection(HOST,port),1)

async def front_tls(host):
    try: r,w=await local(UPSTREAM)
    except OSError: r,w=await local(FRONT)
    try:
        w.write(('CONNECT %s:443 HTTP/1.1\r\nHost: %s:443\r\n\r\n'%(host,host)).encode())
        await w.drain()
        hdr=await r.readuntil(b'\r\n\r\n')
        if hdr.split(b' ',2)[1]!=b'200': return False
        # Conduct only a TLS handshake. No page fetch, cookies or user data.
        ctx=tls_context()
        objin,objout=ssl.MemoryBIO(),ssl.MemoryBIO()
        tls=ctx.wrap_bio(objin,objout,server_hostname=host)
        while True:
            try:
                tls.do_handshake()
                return True
            except ssl.SSLWantReadError:
                w.write(objout.read())
                await w.drain()
                data=await r.read(16384)
                if not data: return False
                objin.write(data)
    finally:
        w.close()

async def reachable(host):
    try: return await asyncio.wait_for(front_tls(host),5)
    except Exception: return False

async def use_proxy():
    global next_check,online
    async with lock:
        if time.monotonic()<next_check: return online
        # A successful connection to either independent host keeps the proxy.
        tasks=[asyncio.create_task(reachable(h)) for h in ('www.apple.com','www.cloudflare.com')]
        try:
            online=False
            for finished in asyncio.as_completed(tasks):
                if await finished:
                    online=True
                    break
        finally:
            for task in tasks: task.cancel()
        next_check=time.monotonic()+(25 if online else 8)
        return online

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

async def raw_direct(hdr):
    host,port,hdr=target(hdr)
    r,w=await asyncio.wait_for(asyncio.open_connection(host,port),12)
    return r,w,hdr

PROFILE=Path(__file__).with_name('residential.json')

async def socks(reader,writer,hdr,user,password):
    import ipaddress
    host,port,body=target(hdr)
    read=reader.readexactly
    method=2 if user else 0
    writer.write(bytes([5,1,method]))
    if await read(2)!=bytes([5,method]): raise ValueError()
    if user:
        u,p=user.encode(),password.encode()
        writer.write(bytes([1,len(u)])+u+bytes([len(p)])+p)
        if await read(2)!=b'\x01\x00': raise ValueError()
    try: ip=ipaddress.ip_address(host)
    except ValueError:
        name=host.encode('idna')
        dest=bytes([3,len(name)])+name
    else: dest=bytes([1 if ip.version==4 else 4])+ip.packed
    writer.write(b'\x05\x01\x00'+dest+port.to_bytes(2,'big'))
    reply=await read(4)
    if reply[:3]!=b'\x05\x00\x00': raise ValueError()
    size=(await read(1))[0] if reply[3]==3 else {1:4,4:16}[reply[3]]
    await read(size+2)
    if body is not None:
        writer.write(body)
        await writer.drain()
        return b''
    return b'HTTP/1.1 200 Connection Established\r\n\r\n'

async def residential(reader,writer,hdr):
    node=json.loads(PROFILE.read_bytes()) if PROFILE.exists() else json.loads(NODE.read_bytes())["proxies"][0]
    host=node['server']
    port=int(node['port'])
    kind=node['type']
    if kind not in ('http','https','socks5') or not 1<=port<=65535: raise ValueError()
    if not re.fullmatch('[a-zA-Z0-9.:-]+',host): raise ValueError()
    endpoint=(('[%s]'%host if ':' in host else host)+':'+str(port)).encode()
    writer.write(b'CONNECT '+endpoint+b' HTTP/1.1\r\nHost: '+endpoint+b'\r\n\r\n')
    await writer.drain()
    reply=await reader.readuntil(b'\r\n\r\n')
    if reply.split(b' ',2)[1]!=b'200': raise ValueError()
    user,password=node.get('username',''),node.get('password','')
    if kind=='socks5':
        return await socks(reader,writer,hdr,user,password)
    if kind=='https':
        ctx=tls_context()
        if hasattr(writer,'start_tls'):
            await writer.start_tls(ctx,server_hostname=host)
        else:
            protocol=writer.transport.get_protocol()
            tls=await asyncio.get_running_loop().start_tls(writer.transport,protocol,ctx,server_hostname=host)
            if tls is None: raise ValueError()
            writer._transport=tls
            protocol._over_ssl=True
    auth=base64.b64encode((user+':'+password).encode())
    lines=hdr[:-4].split(b'\r\n')
    clean=[lines[0]]
    tunnel=lines[0].startswith(b'CONNECT ')
    for line in lines[1:]:
        name,sep,_=line.partition(b':')
        if not sep or not re.fullmatch(rb'[A-Za-z0-9_-]+',name): raise ValueError()
        if name.lower() not in (b'proxy-authorization',b'connection',b'proxy-connection'):
            clean.append(line)
    if not tunnel: clean.append(b'Connection: close')
    if user: clean.append(b'Proxy-Authorization: Basic '+auth)
    writer.write(b'\r\n'.join(clean)+b'\r\n\r\n')
    await writer.drain()
    response=await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'),30)
    code=response.split(b' ',2)[1]
    if code==b'407' or (tunnel and code!=b'200'): raise ValueError()
    return response

async def serve(r,w,chain=False):
    global next_check
    other=None
    sent=False
    tasks=[]
    try:
        hdr=await asyncio.wait_for(r.readuntil(b'\r\n\r\n'),40)
        if not re.match(rb'^(CONNECT [^ ]+|[A-Z]+ http://[^ ]+) HTTP/1\.[01]\r\n',hdr):raise ValueError()
        if chain:
            # Only Clash-selected proxy traffic arrives here. No direct fallback.
            if not hdr.startswith(b'CONNECT ') or not await active(): raise ValueError()
            rr,other=await local(UPSTREAM)
            response=await asyncio.wait_for(residential(rr,other,hdr),45)
            w.write(response)
            await w.drain()
            sent=True
        else:
            browser_streams.add(w)
            if strict():
                # Follow Clash's current mode (rule or global) without direct fallback.
                rr,other=await local(FRONT)
            else:
                try:
                    rr,other=await local(FRONT)
                except (OSError,asyncio.TimeoutError):
                    next_check=0
                    if strict(): raise ValueError()
                    rr,other,hdr=await raw_direct(hdr)
                else:
                    if not await use_proxy():
                        other.close()
                        if strict(): raise ValueError()
                        # Avoid TUN intercepting and re-proxying the fallback.
                        rr,other=await local(18761)
                if strict(): raise ValueError()
        if not sent:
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
        browser_streams.discard(w)
        if other: other.close()
        w.close()

async def main():
    global lock
    lock=asyncio.Lock()
    async def outbound(r,w):
        await serve(r,w,True)
    browsers=await asyncio.start_server(serve,HOST,18758)
    relay=await asyncio.start_server(outbound,HOST,18762)
    async with browsers, relay:
        await asyncio.gather(browsers.serve_forever(),relay.serve_forever(),watch_mode())
asyncio.run(main())
