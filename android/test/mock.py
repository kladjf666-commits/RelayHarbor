"""Emulator-only HTTP fixtures. No network forwarding, no external addresses."""
import socketserver
import threading
import time

class Chain(socketserver.StreamRequestHandler):
    def request_line(self):
        line = self.rfile.readline(4096)
        while self.rfile.readline(4096) not in (b"\r\n",b"\n",b""):
            pass
        return line

    def handle(self):
        self.connection.settimeout(8)
        port = self.server.server_address[1]
        try:
            line = self.request_line()
            verdict = b"DIRECT"
            if port == 39191:
                if not line.startswith(b"CONNECT 10.0.2.2:39"):
                    return
                self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                verdict = b"FRONT"
                if line.startswith(b"CONNECT 10.0.2.2:39197 "):
                    self.request_line()
                    self.wfile.write(b"HTTP/1.1 407 Proxy Authentication Required\r\n\r\n")
                    return
                if line.startswith(b"CONNECT 10.0.2.2:39192 "):
                    line = self.request_line()
                    if not line.startswith(b"CONNECT 10.0.2.2:39"):
                        return
                    verdict = b"RESIDENTIAL"
                    self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                line = self.request_line()
            if line.startswith((b"HEAD /generate_204 ", b"GET /generate_204 ")):
                time.sleep(.065)
                print("Latency check",verdict.decode(),flush=True)
                self.wfile.write(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            elif line.startswith(b"GET /location "):
                value = {b"DIRECT": b"1", b"FRONT": b"2", b"RESIDENTIAL": b"3"}[verdict]
                body = b'{"ip":"192.0.2.'+value+b'","country":"ZZ","loc":"30,'+value+b'0"}'
                self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body)+body)
            elif line.startswith(b"HEAD /denied "):
                self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            elif line.startswith(b"HEAD /slow "):
                time.sleep(3)
            elif line.startswith(b"GET /probe "):
                print(verdict.decode(), flush=True)
                self.wfile.write(b"HTTP/1.1 200 "+verdict+b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            # Let the emulator consume the response before the host closes the socket.
            self.connection.settimeout(1)
            self.rfile.read(1)
        except (OSError, TimeoutError):
            pass

if __name__=="__main__":
    for p in [39191,39193,39194,39195]:
        server=socketserver.ThreadingTCPServer(("127.0.0.1",p),Chain)
        threading.Thread(target=server.serve_forever,daemon=True).start()
    print("Local probe ready",flush=True)
    threading.Event().wait(3600)
