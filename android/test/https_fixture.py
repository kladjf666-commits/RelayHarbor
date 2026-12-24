"""Loopback-only test origin. Supply an empty scratch directory for the ephemeral certificate."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import base64, ipaddress, ssl, sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

root = Path(sys.argv[1])
root.mkdir(exist_ok=False)
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Fixture")])
now = datetime.now(timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(hours=1))
        .not_valid_after(now+timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("10.0.2.2"))]),False)
        .sign(key, hashes.SHA256()))
pem = root / "temporary.pem"
pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(str(pem))
pem.unlink()
(root/"public.txt").write_bytes(base64.b64encode(cert.public_bytes(serialization.Encoding.DER)))
fixture = Path(__file__).with_name("fixture.txt").read_bytes()

class Origin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ssl.SSLEOFError):
            pass  # The size limit intentionally closes the large response early.

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = {
            "/html": b"<html>fixture</html>",
            "/empty": b"",
            "/invalid": b"ss://!invalid",
            "/big": b"A"*(6*1024*1024+1),
            "/links": b"trojan://fixture@127.0.0.1:39101#First\nhy2://fixture@127.0.0.1:39102#Second",
        }.get(self.path,base64.b64encode(fixture))
        self.send_response(200)
        self.send_header("Content-Disposition","attachment; filename*=UTF-8''Lab%20Nodes.yaml")
        if self.path == "/valid":
            self.send_header("profile-title","base64:"+base64.b64encode("测试线路".encode()).decode())
        self.send_header("Subscription-Userinfo","upload=10; download=20; total=100; expire=1893456000")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

server = ThreadingHTTPServer(("127.0.0.1",39200), Origin)
server.socket = tls.wrap_socket(server.socket, server_side=True)
server.serve_forever()
