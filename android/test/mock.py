"""Emulator-only HTTP fixtures. No network forwarding, no external addresses."""
import hashlib
import json
import os
from pathlib import Path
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
                if line.startswith((b"CONNECT 10.0.2.2:39192 ", b"CONNECT 10.0.2.2:39196 ")):
                    backup = line.startswith(b"CONNECT 10.0.2.2:39196 ")
                    line = self.request_line()
                    if not line.startswith(b"CONNECT 10.0.2.2:39"):
                        return
                    verdict = b"BACKUP" if backup else b"RESIDENTIAL"
                    self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                line = self.request_line()
            if line.startswith((b"HEAD /generate_204 ", b"GET /generate_204 ")):
                time.sleep(.065)
                print("Latency check",verdict.decode(),flush=True)
                self.wfile.write(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            elif line.startswith(b"GET /apk-") and "RH_TEST_UPDATE" in os.environ:
                apk = Path(os.environ["RH_TEST_UPDATE"])
                print("APK", verdict.decode(), line.split()[1].decode(), flush=True)
                if line.startswith(b"GET /apk-redirect "):
                    self.wfile.write(b"HTTP/1.1 302 Found\r\nContent-Security-Policy: "+b"x"*5000+
                                     b"\r\nLocation: https://release-assets.githubusercontent.com/fixture\r\nContent-Length: 0\r\n\r\n")
                    return
                if line.startswith(b"GET /apk-meta "):
                    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
                    if apk.with_suffix(".bad").exists():
                        digest = "0"*64
                    asset = dict(name=apk.name, size=apk.stat().st_size, state="uploaded", digest="sha256:"+digest)
                    release = dict(tag_name="android-1.1.1", draft=False, prerelease=False, assets=[asset])
                    body = json.dumps(release).encode()
                    self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body)+body)
                elif line.startswith(b"GET /apk-data "):
                    self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % apk.stat().st_size)
                    with apk.open("rb") as stream:
                        while block := stream.read(262144):
                            self.wfile.write(block)
                            time.sleep(.025)
            elif line.startswith((b"GET /updates ", b"GET /updates-ok ", b"GET /updates-direct ", b"GET /updates-down ")):
                print("Update", verdict.decode(), flush=True)
                if (verdict == b"DIRECT" and line.startswith(b"GET /updates ") or
                        verdict == b"FRONT" and line.startswith(b"GET /updates-direct ") or
                        line.startswith(b"GET /updates-down ")):
                    time.sleep(2)
                    self.wfile.write(b"HTTP/1.1 503 Unavailable\r\nContent-Length: 0\r\n\r\n")
                    return
                tags = ["windows-99.0", "android-1.9", "android-1.10", "android-1.10-beta", "android-20.0", "android-30.0"]
                releases = [dict(tag_name=tag, draft=i==4, prerelease=i==5) for i, tag in enumerate(tags)]
                releases[0]["body"] = "x"*20000
                body = json.dumps(releases).encode()
                self.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                for chunk in [body[:64], body[64:]]:
                    self.wfile.write(b"%x\r\n" % len(chunk)+chunk+b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
            elif line.startswith(b"GET /location "):
                value = {b"DIRECT": b"1", b"FRONT": b"2", b"RESIDENTIAL": b"3", b"BACKUP": b"4"}[verdict]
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
