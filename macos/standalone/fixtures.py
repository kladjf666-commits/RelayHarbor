"""Local TLS and authenticated proxy fixtures. Never dial a requested destination."""

import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import select
import socket
import socketserver
import ssl
import subprocess
import threading


def certificate(folder):
    cert, key = folder / 'ca.pem', folder / 'server.key'
    config = folder / 'openssl.cnf'
    config.write_text("""[req]
distinguished_name=dn
prompt=no
x509_extensions=ext
[dn]
CN=Fixture Authority
[ext]
basicConstraints=critical,CA:true
keyUsage=critical,keyCertSign,cRLSign
[leaf]
basicConstraints=critical,CA:false
subjectAltName=IP:127.0.0.1,DNS:page.test,DNS:home.test
extendedKeyUsage=serverAuth
""")
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-days', '1', '-config', config, '-keyout', folder / 'ca.key', '-out', cert],
                   check=True, capture_output=True, timeout=15)
    subprocess.run(['/usr/bin/openssl', 'req', '-new', '-newkey', 'rsa:2048', '-nodes',
                    '-subj', '/CN=127.0.0.1', '-keyout', key, '-out', folder / 'leaf.csr'],
                   check=True, capture_output=True, timeout=15)
    subprocess.run(['/usr/bin/openssl', 'x509', '-req', '-in', folder / 'leaf.csr',
                    '-CA', cert, '-CAkey', folder / 'ca.key', '-CAcreateserial', '-days', '1',
                    '-extfile', config, '-extensions', 'leaf', '-out', folder / 'leaf.pem'],
                   check=True, capture_output=True, timeout=15)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / 'leaf.pem', key)
    return context


class Subscription(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        body = self.server.body
        self.send_response(200)
        self.send_header('Profile-Title', 'base64:' + base64.b64encode(self.server.title.encode()).decode())
        self.send_header('Content-Disposition', 'attachment; filename="Fallback.yaml"')
        self.send_header('Subscription-Userinfo', 'upload=10;download=90;total=1000;expire=1900000000')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def relay_page(stream, server):
    # The address in the request is never dialled. Tunnel only to the local
    # fixture so that CONNECT can carry a complete, independently verified TLS session.
    with socket.create_connection(('127.0.0.1', server.page.server_port), timeout=3) as page:
        channel = (stream, page)
        while True:
            pending = isinstance(stream, ssl.SSLSocket) and stream.pending()
            ready = [stream] if pending else select.select(channel, [], [], 4)[0]
            if not ready:
                return
            for sock in ready:
                try:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (page if sock is stream else stream).sendall(data)
                except OSError:
                    return


class WebPage(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.accepted += 1
        self.send_response(200)
        self.send_header('Content-Length', '4')
        self.end_headers()
        self.wfile.write(b'PAGE')

    def do_HEAD(self):
        self.server.accepted += 1
        self.send_response(204)
        self.end_headers()


class AuthHTTP(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        if self.headers.get('Proxy-Authorization') != 'Basic ' + base64.b64encode(b'fixture:dummy').decode():
            self.server.denied += 1
            self.send_error(407)
            return
        self.server.accepted += 1
        self.send_response(200)
        self.end_headers()
        if hasattr(self.server, 'page'):
            return relay_page(self.connection, self.server)
        self.handle_one_request()

    def do_GET(self):
        self.wfile.write(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nHOME')


class AuthSOCKS(socketserver.StreamRequestHandler):
    def handle(self):
        read, write = self.rfile.read, self.wfile.write

        def field():
            return read(int.from_bytes(read(1), 'big'))

        if read(1) != b'\x05' or 2 not in field():
            return
        write(b'\x05\x02')
        if read(1) != b'\x01' or (field(), field()) != (b'fixture', b'dummy'):
            self.server.denied += 1
            write(b'\x01\x01')
            return
        write(b'\x01\x00')
        if read(3) != b'\x05\x01\x00':
            return
        kind = read(1)
        if kind == b'\x03':
            field()
        else:
            read(4 if kind == b'\x01' else 16)
        read(2)
        self.server.accepted += 1
        write(b'\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00')
        if hasattr(self.server, 'page'):
            return relay_page(self.connection, self.server)
        if self.rfile.readline(4096).startswith(b'GET '):
            while self.rfile.readline(4096) not in (b'', b'\r\n'):
                pass
            write(b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nHOME')


@contextmanager
def local_server(handler, context=None):
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        server.accepted = server.denied = 0
        if context:
            server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class NodeDNS(socketserver.BaseRequestHandler):
    """Loopback only, with no recursion or real upstream."""
    def handle(self):
        import struct
        packet, stream = self.request
        end = packet.index(b'\0', 12) + 5
        question = packet[12:end]
        name = question[:-5]
        labels = []
        while name:
            length = name[0]
            labels.append(name[1:length + 1].decode('ascii'))
            name = name[length + 1:]
        self.server.queries.append('.'.join(labels))
        answer = b''
        if question[-4:] == b'\0\1\0\1':
            answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 30, 4) + socket.inet_aton('127.0.0.1')
        reply = packet[:2] + struct.pack('!5H', 0x8180, 1, int(bool(answer)), 0, 0)
        stream.sendto(reply + question + answer, self.client_address)


class DelayFront(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        self.send_response(200)
        self.end_headers()
        self.handle_one_request()

    def do_HEAD(self):
        self.server.accepted += 1
        self.send_response(204)
        self.end_headers()
