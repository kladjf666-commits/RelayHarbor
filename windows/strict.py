"""Per-profile Firefox HTTP gateway. No direct or mixed-port fallback."""
import asyncio
import contextlib
import ipaddress
import re
import time
import socket
import sys
import urllib.parse

import browser_proxy


class StrictIngress:
    def __init__(self, controller):
        self.controller = dict(controller, preference=lambda: None)
        self.epoch = 0
        self.pinned = None
        self.sessions = {}
        self.server = None
        self.last_verified = None
        self.rejected = 0

    async def listen(self, port=0):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            if sys.platform == "darwin":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(('127.0.0.1', port))
            sock.setblocking(False)
            self.server = await asyncio.start_server(self.accept, sock=sock, limit=16384)
            return self.server.sockets[0].getsockname()[1]
        except BaseException:
            sock.close()
            raise

    def revoke(self):
        """Synchronous revocation on the relay loop precedes any controller I/O."""
        self.epoch += 1
        self.pinned = None
        self.last_verified = None
        for task, streams in tuple(self.sessions.items()):
            for writer in streams:
                writer.transport.abort()
            task.cancel()

    async def arm(self, expected):
        self.revoke()
        epoch = self.epoch
        actual = await asyncio.to_thread(browser_proxy.route, self.controller)
        if epoch != self.epoch or actual != expected or 'name' not in actual:
            raise browser_proxy.Blocked()
        self.pinned = actual

    async def close(self):
        self.revoke()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        await asyncio.gather(*tuple(self.sessions),return_exceptions=True)

    @staticmethod
    def destination(line):
        method, target, version = line.decode('ascii').split(' ')
        if method != 'CONNECT' or version not in ('HTTP/1.1','HTTP/1.0'):
            raise ValueError()
        parsed = urllib.parse.urlsplit('//' + target)
        if (not parsed.hostname or not parsed.port or parsed.username is not None
                or parsed.path or parsed.query or parsed.fragment):
            raise ValueError()
        host = parsed.hostname.lower().rstrip('.')
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if '.' not in host or host.endswith(('.localhost','.local','.lan','.home.arpa')):
                raise ValueError()
        else:
            if not ip.is_global:
                raise ValueError()
        return host, parsed.port

    @classmethod
    def parse(cls,request):
        first,*fields=request[:-4].split(b'\r\n')
        if first.startswith(b'CONNECT '):
            return (*cls.destination(first),None)
        method,uri,version=first.decode('ascii').split(' ')
        url=urllib.parse.urlsplit(uri)
        if (not re.fullmatch('[A-Z]+',method) or version not in ('HTTP/1.0','HTTP/1.1')
                or url.scheme!='http' or not url.hostname or url.username is not None
                or url.fragment or '\\' in uri):
            raise ValueError()
        authority=url.netloc if url.port is not None else url.netloc+':80'
        host,port=cls.destination(('CONNECT '+authority+' HTTP/1.1').encode('ascii'))
        path=urllib.parse.urlunsplit(('', '', url.path or '/',url.query,''))
        clean=[f'{method} {path} {version}'.encode('ascii'), b'Host: '+url.netloc.encode('ascii')]
        for field in fields:
            name,sep,_=field.partition(b':')
            if not sep or not re.fullmatch(rb'[A-Za-z0-9_-]+',name):
                raise ValueError()
            if name.lower() not in (b'host',b'proxy-connection',b'proxy-authorization',b'connection'):
                clean.append(field)
        return host,port,b'\r\n'.join(clean+[b'Connection: close',b'',b''])

    async def relay(self, reader, writer, epoch):
        while True:
            data = await reader.read(65536)
            if not data or epoch != self.epoch:
                return
            writer.write(data)
            await writer.drain()

    async def accept(self, reader, writer):
        epoch, expected = self.epoch, self.pinned
        task = asyncio.current_task()
        streams = self.sessions[task] = [writer]
        jobs = []
        try:
            # Consume the header before closing a denied connection. Windows
            # can reset a socket with unread data and discard the 502 response.
            request = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 5)
            if not expected:
                raise browser_proxy.Blocked()
            host, port, header = self.parse(request)
            before = await asyncio.to_thread(browser_proxy.route,self.controller)
            if epoch != self.epoch or before != expected:
                raise browser_proxy.Blocked()
            upstream, peer = await asyncio.wait_for(
                browser_proxy.tunnel(self.controller,host,port), 21)
            streams.append(peer)
            after = await asyncio.to_thread(browser_proxy.route,self.controller)
            if epoch != self.epoch or after != expected:
                raise browser_proxy.Blocked()
            self.last_verified = time.strftime('%H:%M:%S')
            if header is None:
                writer.write(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            else:
                peer.write(header)
            jobs = [asyncio.create_task(self.relay(reader, peer, epoch)),
                    asyncio.create_task(self.relay(upstream, writer, epoch))]
            await asyncio.wait(jobs,return_when=asyncio.FIRST_COMPLETED)
        except Exception:
            self.rejected += 1
            if not jobs and epoch == self.epoch:
                with contextlib.suppress(Exception):
                    writer.write(b'HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
                    await writer.drain()
        finally:
            for job in jobs:
                job.cancel()
            for stream in streams:
                stream.close()
            self.sessions.pop(task,None)
            await asyncio.gather(*jobs,return_exceptions=True)
