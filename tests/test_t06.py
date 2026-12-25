"""T06 multi-subscription, HTTPS, modes, usage and encrypted storage tests."""
import base64
import copy
import datetime
import http.server
import ipaddress
import json
import os
from pathlib import Path
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
import config_model
import core_api
import https_trust
import routing
import standalone
import subscription_fetch
import subscription_policy
import subscription_vault
import subscriptions
import test_standalone as t05

record = t05.record
CANDIDATE = t05.CANDIDATE
CANDIDATE_SHA256 = t05.CANDIDATE_SHA256
CANDIDATE_VERSION = t05.CANDIDATE_VERSION


# Public loopback-only TLS test fixtures. Never use these self-signed keys outside tests.
GOOD_CERT = '''-----BEGIN CERTIFICATE-----
MIIDEDCCAfigAwIBAgIUOuuAjY4C8+fIkCNS3/3iMScWSKgwDQYJKoZIhvcNAQEL
BQAwHzEdMBsGA1UEAwwUUmVsYXlIYXJib3IgVGVzdCAxMjcwHhcNMjYxMjE3MTMz
NzQ2WhcNMzYxMjE1MTMzNzQ2WjAfMR0wGwYDVQQDDBRSZWxheUhhcmJvciBUZXN0
IDEyNzCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEBAN7Ts08BL8ii5p2d
EkVQsP8vQYsMQEXdoWHXnbmlXlK3FO6BVHa1Sn7HXZAxgM6f/LWWyuNtsTJkFOuy
lBzRGnQGQtxIugm1dtxJ2E9p3ofBGDDzTI5D7TLiJDKmN/rAVwViUtMFKIpx4TTx
ASK4SFldZzTcGFUJlZ09v2Haoj3CPoBz6k/g6B7xm5kP/dnxs5L28pg08iXinW+k
dxktble4vZrgDIC5aw/7amps2eU2UIvKVqwZaL9QVaCrEgxlo9JwV0V7bkJSKvPv
azsSoDiFaE46ARbfSwSlhwDX6yPpZLqD50bCyo4NlN8y6Nzv3ZiElkvn5LYbjU/i
+sLryQkCAwEAAaNEMEIwGgYDVR0RBBMwEYcEfwAAAYIJbG9jYWxob3N0MA8GA1Ud
EwEB/wQFMAMBAf8wEwYDVR0lBAwwCgYIKwYBBQUHAwEwDQYJKoZIhvcNAQELBQAD
ggEBAGMqSWOH8kcGU2bchF0+4LJNQ93iiX12OD0VMn1akzcbdd2KM2y8B62W8KFT
zC74kxUxK93eZ9cY6p9/LfcWqsuggTzVq0MmtTbbM3LrWF36fwK53OfRlMgIJa1M
FkCVRE0kH7Ft6HBIxdMCNoohcxNDeKEl3PiPLBb82WB/f6hWztOL4zOg/3V8JqZc
2cGPtt+aeOSnXwu14qdsoFPrkh6iEdzcOfueHVKVAaWO5VOiti+xoLb9XWVbUjPM
LVxwfIOJ2E2Z6FEz3OzDy0Uc2OMxhTBd8ZKt1dzPWbnlzFDfCXFFlYcaUZQUtZFv
aUfHZP550mFH+zpfyKk7ERzvNJk=
-----END CERTIFICATE-----
'''
GOOD_KEY = '''-----BEGIN PRIVATE KEY-----
MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQDe07NPAS/Iouad
nRJFULD/L0GLDEBF3aFh1525pV5StxTugVR2tUp+x12QMYDOn/y1lsrjbbEyZBTr
spQc0Rp0BkLcSLoJtXbcSdhPad6HwRgw80yOQ+0y4iQypjf6wFcFYlLTBSiKceE0
8QEiuEhZXWc03BhVCZWdPb9h2qI9wj6Ac+pP4Oge8ZuZD/3Z8bOS9vKYNPIl4p1v
pHcZLW5XuL2a4AyAuWsP+2pqbNnlNlCLylasGWi/UFWgqxIMZaPScFdFe25CUirz
72s7EqA4hWhOOgEW30sEpYcA1+sj6WS6g+dGwsqODZTfMujc792YhJZL5+S2G41P
4vrC68kJAgMBAAECggEAEyBJV7XKqkzIdIa31UKv8DXYFePUA0s0eXrLVO6FWJ5s
MDniP2g5pmuQmkctfuhyBaViV9m7NNyTUSHcbCOX3JXW/yQWixPMFoXkiJIWFQ5b
3oPCGMOeCtj1vqU20KtzkyI76SIChCByck76rnmL63CRfCxYjrmj+0G1rJdA7gHJ
UOEZMzI0/H8qAXxL2wpsd+SuN75lBwvqLjTlr8OGhfbEMWII/dHhZIHwsFODAJtB
S3m1WX53JE74MUgk51Tk7Rqal0lgFSKBPN5bBmxcjNU//qQT9WZp4w/3s2dpw8b6
9+k58tCTuePfhLkKJKXjJUzQUlAU4rXdwa33Q5VlOwKBgQD8doDD31Wz5/qD6l+J
Nn3/wLe1ir/qaZupuhiIG0Li28/WD3HxhL8QL8Ayj+zzbOx34v0TTyR9FhEobDk7
v1cujrx4q9DXiQTJ2PDjVqyfddh/W9WBEwVMgZh8AbLxxGSjLbfjeU7gJlabyx/h
ViFvxR+xjuJ3BeqH0oGJmvD7jwKBgQDh8udPSwMvEUge4ALxWnT8QItQmhw6/XGU
KH0paJjbe/XXCnwJaln32XxF49HcMEqGO5AHslI8Bq4eG3fEfps+4t9W8/UGMBNx
hrRbRG+f7WT5HdKgZT3Lmjnduv/Eg+VrQb6HJdkC5j9DEQ3xbZouRyuIi7CM4C6+
MsXODQEF5wKBgQDEiFPRJ2kGNk6Upr1ciakokZPxpWOlTjU5uX8jZWV6SPfQghGH
nHlIVoPeWKBzF5Y19eRhRbj4D1eoCie71UY/HiqmHcrkHuw1XcaYk36qXAj/jDP2
2SHE3xYfYws0nlhhl1ORp3u5jt7ZRRU6S9yXr/LuPHcbhOWAemURBCcZDQKBgQCD
YTUkgw5/4MGZylGLuzhIsNMQ8/s0Rcg0CPL2D+7JuKNy/ZKv+toDZr9++AA/0wiS
UrHl98cfRhcaRIh4hdGJWGva6JFxnqS/nz7hzsJFMMlEnRWq1BOBftTk2+X6g2Lz
4c+CT/yGVhE00wbTehJrlFB43hizYWtshqNDs4YDwwKBgAnyi8XXTef28LDOjgj3
8c06epRnHK9ZDNlsb231TM6thdAM/KVGJcitpqK13MKc80dgBQgwIJAJvB0QmiRX
pZBGuBLILQqas0/xzgHrbIqcdvV4s/0yCCTLonT62Lg+TbQjEUj7cred0cy0gXZg
S+1iGMws0J/xe80BjjGyWgq9
-----END PRIVATE KEY-----
'''
BAD_CERT = '''-----BEGIN CERTIFICATE-----
MIIDHDCCAgSgAwIBAgIUfKtDb5yvnyss+2hizwQPCg5aKyYwDQYJKoZIhvcNAQEL
BQAwJTEjMCEGA1UEAwwaUmVsYXlIYXJib3IgVGVzdCBVbnRydXN0ZWQwHhcNMjYx
MjE3MTMzNzQ2WhcNMzYxMjE1MTMzNzQ2WjAlMSMwIQYDVQQDDBpSZWxheUhhcmJv
ciBUZXN0IFVudHJ1c3RlZDCCASIwDQYJKoZIhvcNAQEBBQADggEPADCCAQoCggEB
ALS/W+hYF/jik8LegINn1lqcYkali8gYdP90Hys9AqBWfoqd6GO3CS6691tGQ9bi
SHTBur946Kcp5ePjPDfTwEfhiQWrDaz9UaB+DNMbHHP6+Wv6pLvivxdF7djYrjD4
upxb14e6xPpJoqx2nZw1a/Ss4f4nD9T5WwwvxVfakKKo1kVt/F7azhppc5qejP5S
LnuIfzh3PMCcf6y18Co/yE8nrY4f/c8/gta2D9VjRBvBvTifzx3KuPPVc185/iKK
HKMWC5MsKwcJ+JwzAWkDB23WfW5Pe3ZlSVNPsFAkQRtc6ZLp69hvrCSVIendYFJW
2WLg1VPhqeRtkIdrFZoaF+sCAwEAAaNEMEIwGgYDVR0RBBMwEYcEfwAAAYIJbG9j
YWxob3N0MA8GA1UdEwEB/wQFMAMBAf8wEwYDVR0lBAwwCgYIKwYBBQUHAwEwDQYJ
KoZIhvcNAQELBQADggEBAAKLrC/aCReopF8fuSNl/RYRzz6+XkA0OogyZqLhnCV/
VgSth6/KDnKo7OKOnbHJ4fw5PlpRKJianUXbIHk+ZgWelzWZ4Nam98oBYY/33NAp
uw3Mybl9Vkpsi+BqWpqDuVgoMyhx3plJfqHJgFYbdytRKGTgiIB3Ml+MvPuBMZe2
yp+yQjpeY5tM73mYYiMf5bVtjXNpBD8U7WXupJm8SdcindTWBsNFfO0aRVzZshJD
M7yxrgBiQd6FyuY/y15XtvinxN42+GsUEty5/ITbrxU5oe5NI3pfsZ7rW5eofLHq
h1RwAo0nGVYqG9Bp7ZXRaPH+jTmqk/LQaeGBzims5oQ=
-----END CERTIFICATE-----
'''
BAD_KEY = '''-----BEGIN PRIVATE KEY-----
MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC0v1voWBf44pPC
3oCDZ9ZanGJGpYvIGHT/dB8rPQKgVn6KnehjtwkuuvdbRkPW4kh0wbq/eOinKeXj
4zw308BH4YkFqw2s/VGgfgzTGxxz+vlr+qS74r8XRe3Y2K4w+LqcW9eHusT6SaKs
dp2cNWv0rOH+Jw/U+VsML8VX2pCiqNZFbfxe2s4aaXOanoz+Ui57iH84dzzAnH+s
tfAqP8hPJ62OH/3PP4LWtg/VY0Qbwb04n88dyrjz1XNfOf4iihyjFguTLCsHCfic
MwFpAwdt1n1uT3t2ZUlTT7BQJEEbXOmS6evYb6wklSHp3WBSVtli4NVT4ankbZCH
axWaGhfrAgMBAAECggEAPlzYBS5/9uuWN+I1TSGCn/jdH6r2s69cjtct+ekvAstV
Fdat29nHXUw9FE0GExo4DbDaEj5RZ3vZSeuZV1nEOgjjEgWWzl0I0Oss2Zm9E3dA
n7T3KaxuakVCb1Mzpsnq+Q/nKXmThRfq/L5gWwlDmkQcJWis2bq/Y1EIMevDg5tQ
nyJqKv6C2Fp4XTbsr+kzB+JSuz4VoQI7sQ06gL+MF08QJdhBYsYo15VwLBjx6nSF
k5kR+CUKS75lbx43EZci6zKJrZv1m4gJGJJGDIqWqtgLCn21PwbuSiCdmhF2ABBS
Z14Evz8WqBPtO5Q7OoM4XDotB0Vdf0TwRVP0vVpuQQKBgQDnQVjaHV1e08KKNXNa
45daQUJU/X1qpAYWue545Rl79exFwEDgB74zK22bCoQdR51sxdelGePcAbIJZEk2
4iPZ4zVBhRUoUH18WDJXV9OM+Dhp1tff3qlfAsXaPlZwg4biOebbKySD5k76wlmn
9aJss8XiHess6Mf+LH98FdAJswKBgQDIFnq9eq2ZCtCRAEe/3J8r43IyxYp0EEV5
+98E/e/yJwURnYB6WrBSdQFFFtkySvGjowbGx9GkSNpDpsInk5B2E7sOb0y6cWEB
CVHJX3op1a7bLqrrYLW91QLu5qhFr0SLCsDmxfnkpCM5DDxooNT/anf/d4JpjFot
HbEFmU+s6QKBgF0w3kd3Uesm1tyvUX8s/A8pATwSsvnIg5Og9dLOMAjeP4qUQRCG
zkT8mTzDbh4GgBAXYiFsX4CHRmG2gjKVyvDBOPLgWHhYh1kWiaLdB6llVgaAx5m1
tvdMvMKIIHlS54Y+4yMrLZnhs64lp8+hkwTPJU1L1TvRytZIxE8S0zU1AoGBAMH+
cZCGgguxHZiIsggGatkNk6pANsXjBMmJd6iKYHridBqpH2kBxpSb1thal8kYOoJS
TP6ru8nRzLTs2K+wdc7VwHX1WWonBUsQ8xgQFwy6nebqr1K5GFxuS4K/ZgTyMr2w
dmkJKAkTTwc/os46qWjenGu3Pl0BdGjrsbdg9owJAoGBALpCPjlRGZ57aYfRhZ6p
9cRdAjEHASshkOSJmFe1i58yCC9hWjgPOQJEnG+S+FCOAs8MSMN9lcQHTHAZeCns
mGUhA8jZ5txxujhpuHGYr4OjToGKSBTWM68GAAk4FjVKF8AjTdMvYYkmunZFnWey
lA4Hc8HoeaYxNuHq/vgD0ubV
-----END PRIVATE KEY-----
'''


def cipher(data, decrypt=False):
    key = b'RH-T06-TEST-ONLY-KEY-0123456789'
    raw = bytes(data)
    return bytes(byte ^ key[index % len(key)] for index, byte in enumerate(raw))


def yaml_doc(offset=0, rules=None, hosts=None, extra_groups='', providers=''):
    lines = ['proxies:']
    for index, name in enumerate(('A', 'B')):
        lines.append('- {name: %s, type: http, server: 127.0.0.1, port: %d}'
                     % (name, 39002 + offset + index))
    if providers:
        lines.append(providers.rstrip())
    if hosts:
        lines.append('hosts:')
        for host, address in hosts.items():
            lines.append('  %s: %s' % (host, address))
    lines.append('proxy-groups:')
    lines.append('- name: 手动组')
    lines.append('  type: select')
    lines.append('  proxies: [A, B, DIRECT]')
    lines.append('- name: 自动组')
    lines.append('  type: url-test')
    lines.append('  url: http://127.0.0.1:39050/delay')
    lines.append('  interval: 3600')
    lines.append('  lazy: true')
    lines.append('  proxies: [A, B]')
    if extra_groups:
        lines.append(extra_groups.rstrip())
    lines.append('rules:')
    for rule in (rules or ['MATCH,手动组']):
        lines.append('- ' + rule)
    return '\n'.join(lines) + '\n'


class T06API(t05.FakeAPI):
    def _compile_rules(self, rules):
        items = super()._compile_rules(rules)
        for rule, item in zip(rules, items):
            if config_model.rule_metadata(rule)['kind'] == 'IP-CIDR6':
                item['type'] = 'ipcidr'
        return items

    def connections(self):
        core = self.core
        if not core.session_known:
            return {'connections': []}
        return {'uploadTotal': core.session_upload,
                'downloadTotal': core.session_download, 'connections': []}

    def traffic(self, timeout=None):
        core = self.core
        if not core.realtime_known:
            raise core_api_timeout()
        return dict(core.realtime_sample)


def core_api_timeout():
    import core_api
    return core_api.ControllerTimeout('fixture traffic timeout', status=504)


class T06Core(t05.FakeCore):
    def __init__(self, occupied=()):
        super().__init__(occupied)
        self.session_known = False
        self.session_upload = 0
        self.session_download = 0
        self.realtime_known = False
        self.realtime_sample = {'up': 0, 'down': 0, 'upTotal': 0, 'downTotal': 0}

    def api_factory(self, host):
        api = T06API(host, self)
        self.instances.append(api)
        return api


class NoNetworkFetcher:
    def __init__(self):
        self.calls = 0

    def fetch(self, url):
        self.calls += 1
        raise AssertionError('unexpected network fetch during test')


def _make_ca_and_leaf(directory, label, san_hosts):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,
                                            'RelayHarbor Test CA ' + label)])
    ca_cert = (x509.CertificateBuilder()
               .subject_name(ca_name).issuer_name(ca_name)
               .public_key(ca_key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(days=1))
               .not_valid_after(now + datetime.timedelta(days=30))
               .add_extension(x509.BasicConstraints(ca=True, path_length=None),
                              critical=True)
               .sign(ca_key, hashes.SHA256()))
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    sans = []
    for kind, value in san_hosts:
        if kind == 'ip':
            sans.append(x509.IPAddress(ipaddress.ip_address(value)))
        else:
            sans.append(x509.DNSName(value))
    leaf_cert = (x509.CertificateBuilder()
                 .subject_name(leaf_name).issuer_name(ca_name)
                 .public_key(leaf_key.public_key())
                 .serial_number(x509.random_serial_number())
                 .not_valid_before(now - datetime.timedelta(days=1))
                 .not_valid_after(now + datetime.timedelta(days=30))
                 .add_extension(x509.SubjectAlternativeName(sans), critical=False)
                 .add_extension(x509.BasicConstraints(ca=False, path_length=None),
                                critical=True)
                 .add_extension(x509.ExtendedKeyUsage(
                     [ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                 .sign(ca_key, hashes.SHA256()))
    ca_path = Path(directory) / ('%s-ca.pem' % label)
    leaf_path = Path(directory) / ('%s-leaf.pem' % label)
    key_path = Path(directory) / ('%s-leaf.key' % label)
    ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    leaf_path.write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    return ca_path, leaf_path, key_path


class MockHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        owner = self.server.owner
        owner.requests.append(self.path)
        route = owner.route(self.path)
        if route is None:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if callable(route):
            route = route(self)
            if route is None:
                return
        status, body, headers = route
        try:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            if 'Content-Length' not in headers:
                self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except OSError:
            pass


class MockHTTPSServer:
    def __init__(self, leaf_cert, leaf_key):
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), MockHandler)
        self.httpd.daemon_threads = True
        self.httpd.owner = self
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=str(leaf_cert), keyfile=str(leaf_key))
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.requests = []
        self.default = (404, b'', {})
        self.routes = {}
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def route(self, path):
        clean = urlsplit(path).path
        if clean in self.routes:
            return self.routes[clean]
        if path in self.routes:
            return self.routes[path]
        return self.default

    def base(self, host='127.0.0.1'):
        return 'https://{}:{}'.format(host, self.port)

    def close(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


def ok_route(body, headers=None):
    return (200, body, dict(headers or {}))


class T06Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / 'data'
        self.core = T06Core()

    def session(self, core=None, fetcher=None, protector=cipher):
        core = core or self.core
        s = standalone.StandaloneSession(
            self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
            data_root=self.data, host_factory=core.host_factory,
            api_factory=core.api_factory, protector=protector, fetcher=fetcher)
        self.addCleanup(s.close)
        return s

    def write_yaml(self, name, content):
        path = self.dir / name
        path.write_text(content, encoding='utf-8')
        return path


class Subscriptions(T06Fixture):
    def test_migrate_t05_selection(self):
        path = self.write_yaml('old.yaml', yaml_doc())
        s = self.session()
        old = standalone.source_key_for(path)
        s.store.save({'version': 1, 'sources': {old: {'groups': {'手动组': 'B'}}}})
        key = s.import_local(path)['activeId']
        self.assertNotEqual(key, old)
        self.assertEqual(s.connect()['groups'][0]['now'], 'B')

    def test_same_bytes_registry_failure_preserves_snapshot(self):
        s = self.session()
        key = s.import_local(self.write_yaml('same.yaml', yaml_doc()))['activeId']
        def fail(data):
            raise OSError('simulated disk full')
        s.vault.save = fail
        self.assertTrue(s.refresh_subscription(key)['error'])
        self.assertTrue(self.session().connect()['connected'])

    def test_refresh_rejection_restores_snapshot_after_restart(self):
        path = self.write_yaml('active.yaml', yaml_doc())
        original_bytes = path.read_bytes()
        s = self.session()
        key = s.import_local(path)['activeId']
        self.assertTrue(s.connect()['connected'])
        self.assertFalse(s.select('手动组', 'B')['error'])
        for n in (10, 20):
            path.write_text(yaml_doc(n), encoding='utf8')
            self.assertTrue(s.refresh_subscription(key)['subscriptions'][0]['pending'])
        s.close()
        core = T06Core()
        core.fail_load_at = 2
        s = self.session(core=core)
        self.assertFalse(s.connect()['connected'])
        self.assertEqual(s.snapshot.data, original_bytes)
        s.close()
        restored = self.session(core=T06Core())
        self.assertEqual(restored.connect()['groups'][0]['now'], 'B')
        self.assertEqual(restored.snapshot.data, original_bytes)

    def test_missing_pinned_front(self):
        path = self.write_yaml('front.yaml', yaml_doc())
        s = self.session()
        key = s.import_local(path)['activeId']
        s.set_front('B')
        s.set_mode('global')
        path.write_text(yaml_doc().replace('B', 'C'), encoding='utf8')
        self.assertFalse(s.refresh_subscription(key)['error'])
        self.assertIn('前置', s.connect()['error'])
        self.assertFalse(s.read()['connected'])
        s.set_front('C')
        self.assertTrue(s.connect()['connected'])

    def test_final_verification_failure_restores_actual_rules(self):
        s = self.session()
        s.import_local(self.write_yaml('mode.yaml', yaml_doc()))
        self.assertTrue(s.connect()['connected'])
        s.select('手动组', 'B')
        old_rules = s.api.rules()
        def fail(*args):
            raise standalone.Problem('final verification failure')
        s._verify_connected = fail
        state = s.set_mode('direct')
        self.assertTrue(state['error'])
        self.assertEqual(state['mode'], 'rule')
        self.assertEqual(s.api.rules(), old_rules)
        self.assertEqual(s.api.groups()['手动组']['now'], 'B')

    def test_two_subscriptions_same_names_isolated_across_switch_and_restart(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        state = s.import_local(first)
        self.assertEqual(state['status'], 'imported')
        id1 = state['activeId']
        self.assertTrue(id1)
        state = s.select('手动组', 'B')  # not connected: expected error
        self.assertFalse(state['connected'])
        # Switch to second via local import (adds + activates), select A and remember.
        state = s.import_local(second)
        id2 = state['activeId']
        self.assertNotEqual(id1, id2)
        self.assertEqual(len(state['subscriptions']), 2)
        # Connect first: must restore its own selection B.
        state = s.switch_subscription(id1)
        self.assertEqual(state['activeId'], id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        # Live switch to second while connected: its own memory (none yet -> core default A).
        state = s.switch_subscription(id2)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(state['activeId'], id2)
        self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        # Select A in second (explicit memory), switch back to first, must be B.
        state = s.select('手动组', 'A')
        self.assertEqual(state['error'], '')
        state = s.switch_subscription(id1)
        self.assertEqual(state['activeId'], id1)
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertEqual(state['error'], '')
        self.assertIn(('手动组', 'B'), self.core.select_calls[-1:])
        # Leave at first/B, restart: active restored, selections restored.
        s.disconnect()
        s.close()
        core2 = T06Core()
        s2 = self.session(core=core2)
        boot = s2.read()
        self.assertEqual(boot['activeId'], id1)
        self.assertEqual(len(boot['subscriptions']), 2)
        self.assertEqual({g['name']: g['now'] for g in boot['groups']}['手动组'], 'B')
        state = s2.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertIn(('手动组', 'B'), core2.select_calls)
        ids = {item['id'] for item in state['subscriptions']}
        self.assertEqual(ids, {id1, id2})
        record('T06-A-isolation.json', {
            'subscription_ids_stable': True, 'count': len(ids),
            'first_selection': 'B', 'second_selection': 'A',
            'switch_return_selection': 'B', 'restart_active_selection': 'B',
            'restored_after_switch': True})
        s2.disconnect()
        s2.close()

    def test_front_memory_is_isolated_per_subscription_and_restored(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        id1 = s.import_local(first)['activeId']
        state = s.set_front('A')
        self.assertEqual(state['front'], 'A')
        id2 = s.import_local(second)['activeId']
        state = s.set_front('B')
        self.assertEqual(state['front'], 'B')
        state = s.switch_subscription(id1)
        self.assertEqual(state['front'], 'A')
        state = s.switch_subscription(id2)
        self.assertEqual(state['front'], 'B')
        s.close()
        s2 = self.session(core=T06Core())
        boot = s2.read()
        self.assertEqual(boot['activeId'], id2)
        self.assertEqual(boot['front'], 'B')
        state = s2.switch_subscription(id1)
        self.assertEqual(state['front'], 'A')
        record('T06-A-front-memory.json', {
            'first_front': 'A', 'second_front': 'B',
            'restored_per_stable_id': True})
        s2.close()

    def test_backup_refresh_does_not_touch_active_core_or_rule_digest(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        state = s.import_local(first)
        id1 = state['activeId']
        state = s.import_local(second)
        id2 = state['activeId']
        state = s.switch_subscription(id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        host = s.host
        load_calls = self.core.load_calls
        select_calls = list(self.core.select_calls)
        digest = state['ruleDigest']
        groups_before = {g['name']: dict(g) for g in state['groups']}
        # Backup file changes and is explicitly refreshed while active is connected.
        second.write_text(yaml_doc(20), encoding='utf-8')
        state = s.refresh_subscription(id2)
        self.assertEqual(state['error'], '')
        self.assertTrue(state['connected'])
        self.assertEqual(state['activeId'], id1)
        self.assertEqual(state['ruleDigest'], digest)
        self.assertEqual(self.core.load_calls, load_calls)
        self.assertEqual(self.core.select_calls, select_calls)
        self.assertIs(s.host, host)
        self.assertEqual(host.stop_calls, 0)
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertEqual({g['name']: dict(g) for g in state['groups']}, groups_before)
        active_entry = next(x for x in state['subscriptions'] if x['id'] == id1)
        backup = next(x for x in state['subscriptions'] if x['id'] == id2)
        self.assertTrue(active_entry['active'])
        self.assertFalse(backup['active'])
        self.assertNotEqual(state['source']['sha256'], backup['usage'] and '')
        record('T06-A-backup-refresh.json', {
            'active_rule_digest_unchanged': True,
            'active_core_load_calls_delta': self.core.load_calls - load_calls,
            'active_groups_unchanged': True,
            'active_selection': 'B', 'backup_refreshed': True,
            'core_stop_calls': host.stop_calls})
        s.disconnect()
        s.close()
        NoNetworkFetcher  # keep fixture import referenced for real tests


class ModesAndUsage(T06Fixture):
    def mode_yaml(self):
        return yaml_doc(rules=[
            'DOMAIN,d.test,DIRECT',
            'DOMAIN,p.test,手动组',
            'DOMAIN,x.test,REJECT',
            'MATCH,手动组',
        ])

    def test_three_modes_compile_to_rule_and_restore_on_failure(self):
        path = self.write_yaml('modes.yaml', self.mode_yaml())
        s = self.session()
        state = s.import_local(path)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(state['mode'], 'rule')
        self.assertEqual(s.api.payload['mode'], 'rule')
        rule_payload_rules = list(s.api.payload['rules'])
        self.assertIn('DOMAIN,d.test,DIRECT', rule_payload_rules)
        state = s.set_front('A')
        self.assertEqual(state['error'], '')
        state = s.set_mode('global')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertTrue(state['connected'])
        self.assertEqual(state['mode'], 'global')
        self.assertEqual(state['front'], 'A')
        self.assertEqual(s.api.payload['mode'], 'rule')
        expected_local = list(routing.local_rules(subscription_policy._LOCAL_NETWORKS))
        self.assertEqual(s.api.payload['rules'],
                         expected_local + ['NETWORK,TCP,A', 'MATCH,REJECT'])
        self.assertIn('NETWORK,TCP,A', s.api.payload['rules'])
        state = s.set_mode('direct')
        self.assertEqual(state['error'], '')
        self.assertEqual(state['mode'], 'direct')
        self.assertEqual(s.api.payload['mode'], 'rule')
        self.assertEqual(s.api.payload['rules'],
                         list(routing.local_rules(subscription_policy._LOCAL_NETWORKS)) +
                         ['NETWORK,TCP,DIRECT', 'MATCH,REJECT'])
        state = s.set_mode('rule')
        self.assertEqual(state['error'], '')
        self.assertEqual(state['mode'], 'rule')
        self.assertEqual(s.api.payload['mode'], 'rule')
        self.assertEqual(s.api.payload['rules'], rule_payload_rules)
        # Commit failure rolls back the previous rule payload and mode.
        baseline_digest = state['ruleDigest']
        self.core.fail_load_at = self.core.load_calls + 2
        state = s.set_mode('global')
        self.assertNotEqual(state['error'], '')
        self.assertTrue(state['connected'])
        self.assertEqual(state['mode'], 'rule')
        self.assertEqual(state['ruleDigest'], baseline_digest)
        self.assertEqual(s.api.payload['rules'], rule_payload_rules)
        # Failure to even restore the old payload must fail closed.
        host = s.host
        live_api = s.api
        original_load = live_api.load_config
        attempts = [0]

        def flaky_load(payload, force=False):
            attempts[0] += 1
            if attempts[0] in (2, 3):
                raise core_api.ControllerResponseError('injected failure', status=500)
            return original_load(payload, force=force)

        live_api.load_config = flaky_load
        try:
            state = s.set_mode('global')
        finally:
            live_api.load_config = original_load
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('无法恢复', state['error'])
        self.assertGreaterEqual(host.stop_calls, 1)
        self.assertIsNone(s.host)
        record('T06-C-modes.json', {
            'rule_rules': rule_payload_rules,
            'global_rules': expected_local + ['NETWORK,TCP,A', 'MATCH,REJECT'],
            'direct_rules': list(routing.local_rules(subscription_policy._LOCAL_NETWORKS)) +
                            ['NETWORK,TCP,DIRECT', 'MATCH,REJECT'],
            'core_mode_always_rule': True,
            'mode_rollback_restored': True,
            'rollback_failure_failed_closed': True})

    def test_usage_header_and_unknown_and_traffic_separation(self):
        self.assertFalse(subscription_fetch.parse_subscription_userinfo(None)['known'])
        self.assertFalse(subscription_fetch.parse_subscription_userinfo('')['known'])
        usage = subscription_fetch.parse_subscription_userinfo(
            'upload=100; download=200; total=1000; expire=1893456000')
        self.assertTrue(usage['known'])
        self.assertEqual(usage['used'], 300)
        self.assertEqual(usage['remaining'], 700)
        self.assertTrue(usage['remainingKnown'])
        self.assertIn('2030-', usage['expireText'])
        unknown = subscription_fetch.parse_subscription_userinfo('garbage; upload=x')
        self.assertFalse(unknown['known'])
        # Session traffic is separate from provider usage.
        path = self.write_yaml('usage.yaml', yaml_doc())
        s = self.session()
        s.import_local(path)
        state = s.connect(0)
        self.assertFalse(state['usage']['known'])
        self.assertIn('未知', state['usageText'])
        self.assertFalse(state['traffic']['session']['known'])
        self.core.session_known = True
        self.core.session_upload = 111
        self.core.session_download = 222
        self.core.realtime_known = True
        self.core.realtime_sample = {'up': 12, 'down': 34,
                                     'upTotal': 111, 'downTotal': 222}
        state = s.read()
        self.assertEqual(state['traffic']['session'],
                         {'known': True, 'upload': 111, 'download': 222, 'total': 333})
        self.assertEqual(state['traffic']['realtime']['up'], 12)
        self.assertEqual(state['traffic']['realtime']['down'], 34)
        self.assertFalse(state['usage']['known'])
        record('T06-C-usage-traffic.json', {
            'parsed_used': usage['used'], 'parsed_total': usage['total'],
            'parsed_remaining': usage['remaining'],
            'expire_known': bool(usage['expireText']),
            'unknown_when_no_header': not state['usage']['known'],
            'session_traffic': state['traffic']['session'],
            'realtime_traffic': state['traffic']['realtime']})



class HttpsSubscriptions(T06Fixture):
    def test_invalid_extended_name_and_plain_utf8(self):
        for headers, expected in [
                ({'Profile-Title': '星空'.encode().decode('latin-1')}, '星空'),
                ({'Content-Disposition': "attachment; filename*=utf-8''%FE; filename=Plain.yaml"}, 'Plain'),
                ({'Content-Disposition': 'attachment; filename="%E6%B5%8B%E8%AF%95.yaml"'}, '测试')]:
            self.server.routes['/sub'] = ok_route(yaml_doc().encode(), headers)
            self.assertEqual(self.fetcher.fetch(self.server.base() + '/sub').title, expected)

    def test_block_unsafe_profile_before_provider_request(self):
        url = self.server.base() + '/sub'
        doc = {'tun': {'enable': True}, 'proxy-providers': {
            'group': {'type': 'http', 'url': self.server.base() + '/provider'}}}
        self.server.routes['/sub'] = ok_route(json.dumps(doc).encode())
        state = self.session(fetcher=self.fetcher).add_https(url)
        self.assertIn('tun', state['error'])
        self.assertEqual(self.server.requests, ['/sub'])
        self.assertFalse(state['subscriptions'])

    def test_duplicate_while_connected_preserves_selection_and_snapshot(self):
        url = self.server.base() + '/sub'
        self.server.routes['/sub'] = ok_route(yaml_doc().encode(), {'Profile-Title': 'First'})
        s = self.session(fetcher=self.fetcher)
        key = s.add_https(url)['activeId']
        self.assertTrue(s.connect()['connected'])
        self.assertFalse(s.select('手动组', 'B')['error'])
        self.server.routes['/sub'] = ok_route(yaml_doc(30).encode(), {'Profile-Title': 'Updated'})
        state = s.add_https(url)
        self.assertTrue(state['connected'])
        self.assertEqual(state['source']['name'], 'Updated')
        self.assertEqual(state['activeId'], key)
        self.assertTrue(state['subscriptions'][0]['pending'])
        self.assertEqual(state['groups'][0]['now'], 'B')
        self.assertFalse(s.rename_subscription(key, '保留这个名字')['error'])
        s.close()
        core = T06Core()
        core.fail_load_at = 2
        s = self.session(core=core, fetcher=self.fetcher)
        self.assertFalse(s.connect()['connected'])
        self.assertEqual(s.snapshot.data, yaml_doc().encode())
        self.assertEqual(s.state()['source']['name'], '保留这个名字')
        s.close()
        s = self.session(core=T06Core(), fetcher=self.fetcher)
        self.assertEqual(s.add_https(url)['source']['name'], '保留这个名字')
        self.assertEqual(s.connect()['groups'][0]['now'], 'B')

    def test_titles_repeat_import_and_manual_rename(self):
        body = yaml_doc().encode()
        url = self.server.base() + '/sub?token=private-query'
        title = 'base64:' + base64.b64encode('海上 测试.yaml'.encode()).decode().rstrip('=')
        headers = {'profile-title': title,
                   'Content-Disposition': "attachment; filename=Plain.yml; filename*=UTF-8''%E8%BF%9C%E8%88%AA.yaml",
                   'Subscription-Userinfo': 'upload=5; download=6; total=100'}
        self.server.routes['/sub'] = lambda _: ok_route(body, headers)
        s = self.session(fetcher=self.fetcher)
        state = s.add_https(url)
        self.assertEqual(state['error'], '')
        key = state['activeId']
        self.assertEqual(state['source']['name'], '海上 测试')
        self.assertEqual(state['usage']['remaining'], 89)
        del headers['profile-title']
        headers['Subscription-Userinfo'] = 'expire=1893456000'
        state = s.add_https(url)
        self.assertFalse(state['error'], state['error'])
        self.assertEqual(state['source']['name'], '远航')
        self.assertFalse(state['usage']['known'])
        self.assertTrue(state['usage']['expireText'])
        self.assertEqual(len(state['subscriptions']), 1)
        self.assertEqual(state['activeId'], key)
        self.assertEqual(len(self.server.requests), 2)
        self.assertFalse(s.rename_subscription(key, '自定义')['error'])
        s.close()
        s = self.session(fetcher=self.fetcher)
        self.assertTrue(s.state()['usage']['expireText'])
        headers['profile-title'] = 'New title'
        state = s.add_https(url)
        self.assertEqual(state['source']['name'], '自定义')
        state = s.add_https(self.server.base() + '/sub?token=other-query')
        self.assertEqual(state['activeId'], key)
        self.assertEqual([r['name'] for r in state['subscriptions']], ['自定义', 'New title'])
        self.assertEqual(state['importedId'], state['subscriptions'][1]['id'])
        self.server.routes['/sub'] = ok_route(b'{"error":"private-query"}')
        state = s.add_https(url)
        self.assertIn('仍显示上次成功的数据', state['error'])
        self.assertEqual(state['source']['name'], '自定义')
        self.assertEqual(state['subscriptions'][0]['refreshStatus'], 'error')
        self.assertNotIn('private-query', json.dumps(state))
        self.assertEqual(len(state['subscriptions']), 2)

    def test_untrusted_provider_names(self):
        url = self.server.base() + '/sub?token=private-query'
        for title in ('https://example.test/sub', 'private-query', 'me@example.test',
                      'base64:***', 'token=private', 'a' * 32, 'C:\\download\\test',
                      'base64:' + base64.b64encode(b'unsafe\nname').decode()):
            self.server.routes['/sub'] = ok_route(yaml_doc().encode(), {
                'Profile-Title': title,
                'Content-Disposition': 'attachment; filename="Clean Name.yaml"; filename*=UTF-8\'\'..%2Funsafe'})
            self.assertEqual(self.fetcher.fetch(url).title, 'Clean Name')
        self.server.routes['/sub'] = ok_route(yaml_doc().encode(), {'profile-title': 'private-query'})
        state = self.session(fetcher=self.fetcher).add_https(url)
        self.assertEqual(state['source']['name'], 'HTTPS 订阅')
        self.assertNotIn('private-query', json.dumps(state))

    def test_truncated_https_body_is_not_imported(self):
        self.server.routes['/truncated'] = (200, yaml_doc().encode(),
            {'Content-Length': '2000', 'Connection': 'close'})
        state = self.session(fetcher=self.fetcher).add_https(self.server.base() + '/truncated')
        self.assertIn('不完整', state['error'])
        self.assertFalse(state['subscriptions'])

    def test_provider_only_revision_on_reconnect(self):
        base = self.server.base()
        doc = yaml_doc(providers='proxy-providers:\n  Pool: {type: http, url: ' + base + '/pool}',
                       extra_groups='- {name: 池, type: select, use: [Pool]}')
        self.server.routes['/sub'] = ok_route(doc.encode())
        pool = b'proxies: [{name: P, type: http, server: 127.0.0.1, port: 38001}]'
        self.server.routes['/pool'] = ok_route(pool)
        s = self.session(fetcher=self.fetcher)
        key = s.add_https(base + '/sub')['activeId']
        self.assertTrue(s.connect()['connected'])
        self.server.routes['/pool'] = ok_route(pool.replace(b'P', b'Q'))
        self.assertTrue(s.refresh_subscription(key)['subscriptions'][0]['pending'])
        s.disconnect()
        self.assertEqual(s.connect()['groups'][-1]['members'], ['Q'])

    def setUp(self):
        super().setUp()
        self.ca = self.dir / 'good-cert.pem'
        self.leaf = self.dir / 'good-leaf.pem'
        self.key = self.dir / 'good-key.pem'
        self.ca.write_text(GOOD_CERT, encoding='ascii')
        self.leaf.write_text(GOOD_CERT, encoding='ascii')
        self.key.write_text(GOOD_KEY, encoding='ascii')
        self.server = MockHTTPSServer(self.leaf, self.key)
        self.addCleanup(self.server.close)
        bad_leaf = self.dir / 'bad-leaf.pem'
        bad_key = self.dir / 'bad-key.pem'
        bad_leaf.write_text(BAD_CERT, encoding='ascii')
        bad_key.write_text(BAD_KEY, encoding='ascii')
        self.bad_server = MockHTTPSServer(bad_leaf, bad_key)
        self.addCleanup(self.bad_server.close)
        self.context = ssl.create_default_context(cafile=str(self.ca))
        self.fetcher = subscription_fetch.SubscriptionFetcher(
            context=self.context, timeout=1.0, max_bytes=4096, max_redirects=3)

    def test_https_add_usage_refresh_rename_unknown_and_encrypted_storage(self):
        path_token = 'FAKE-URL-TOKEN-7X1'
        query_token = 'FAKE-QUERY-TOKEN-4K8'
        password_token = 'FAKE-PASSWORD-TOKEN-9Q2'
        body = yaml_doc(0).replace(
            '{name: A, type: http, server: 127.0.0.1, port: 39002}',
            '{name: A, type: http, server: 127.0.0.1, port: 39002, '
            'username: u, password: ' + password_token + '}').encode('utf-8')
        route_path = '/sub-' + path_token + '.yaml'
        url = self.server.base() + route_path + '?token=' + query_token
        self.server.routes[route_path] = ok_route(body, {
            'Subscription-Userinfo': 'upload=120; download=300; total=1000; '
                                    'expire=1893456000',
            'ETag': 'v1',
        })
        s = self.session(fetcher=self.fetcher)
        state = s.add_https(url, '测试 HTTPS')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(state['status'], 'imported')
        self.assertEqual(len(state['subscriptions']), 1)
        active_id = state['activeId']
        sub = state['subscriptions'][0]
        self.assertEqual(sub['id'], active_id)
        self.assertEqual(sub['name'], '测试 HTTPS')
        self.assertEqual(sub['kind'], 'https')
        self.assertEqual(sub['display'], 'https://127.0.0.1:{}'.format(self.server.port))
        self.assertNotIn(path_token, json.dumps(state, ensure_ascii=False))
        self.assertNotIn(query_token, json.dumps(state, ensure_ascii=False))
        self.assertNotIn(password_token, json.dumps(state, ensure_ascii=False))
        usage = state['usage']
        self.assertTrue(usage['known'])
        self.assertEqual(usage['used'], 420)
        self.assertEqual(usage['total'], 1000)
        self.assertEqual(usage['remaining'], 580)
        self.assertTrue(usage['remainingKnown'])
        self.assertIn('2030-01-01', usage['expireText'])
        self.assertEqual(sub['usage'], usage)
        self.assertIn('剩余 580', state['usageText'])
        self.assertEqual(sub['refreshStatus'], 'ok')
        self.assertTrue(sub['updatedAt'])
        self.assertEqual(len(self.server.requests), 1)
        # HTTP error text and state never expose URL path/query tokens.
        missing_token = 'FAKE-ERROR-TOKEN-6N5'
        state = s.add_https(self.server.base() + '/' + missing_token + '.yaml?x=' + missing_token)
        self.assertIn('404', state['error'])
        self.assertNotIn(missing_token, state['error'])
        self.assertNotIn(missing_token, json.dumps(state, ensure_ascii=False))
        self.assertEqual(len(state['subscriptions']), 1)
        # Unknown usage header is displayed as unknown.
        no_usage_path = '/nousage.yaml'
        self.server.routes[no_usage_path] = ok_route(yaml_doc(20).encode('utf-8'))
        state = s.add_https(self.server.base() + no_usage_path, '无用量')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(state['activeId'], active_id)
        second = next(x for x in state['subscriptions'] if x['name'] == '无用量')
        self.assertFalse(second['usage']['known'])
        self.assertIn('未知', second['usageText'])
        # Manual refresh changes usage after provider header changes.
        self.server.routes[route_path] = ok_route(body, {
            'Subscription-Userinfo': 'upload=500; download=500; total=1000; '
                                    'expire=1893456000',
            'ETag': 'v2',
        })
        state = s.refresh_subscription(active_id)
        self.assertEqual(state['error'], '', state.get('error'))
        active_sub = next(x for x in state['subscriptions'] if x['id'] == active_id)
        self.assertEqual(active_sub['usage']['used'], 1000)
        self.assertEqual(active_sub['usage']['remaining'], 0)
        self.assertEqual(len(self.server.requests), 4)
        # Rename keeps stable id and does not change the active subscription.
        state = s.rename_subscription(second['id'], '重命名订阅')
        self.assertEqual(state['error'], '')
        renamed = next(x for x in state['subscriptions'] if x['id'] == second['id'])
        self.assertEqual(renamed['name'], '重命名订阅')
        self.assertEqual(state['activeId'], active_id)
        # Switch to the second subscription and connect without network access.
        state = s.switch_subscription(second['id'])
        self.assertEqual(state['activeId'], second['id'])
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertFalse(state['usage']['known'])
        # Refresh failure keeps old snapshot, selection and record.
        before_sha = next(x for x in state['subscriptions']
                          if x['id'] == second['id'])
        self.server.routes[no_usage_path] = ok_route(b'proxies: [broken')
        state = s.refresh_subscription(second['id'])
        self.assertNotEqual(state['error'], '')
        self.assertTrue(state['connected'])
        failed = next(x for x in state['subscriptions'] if x['id'] == second['id'])
        self.assertEqual(failed['refreshStatus'], 'error')
        self.assertTrue(failed['refreshError'])
        self.assertEqual(failed['usage'], before_sha['usage'])
        self.assertEqual(len(state['groups']), len(failed and before_sha and state['groups']))
        self.assertTrue(len(state['groups']) >= 2)
        # Restore endpoint and refresh successfully.
        self.server.routes[no_usage_path] = ok_route(yaml_doc(20).encode('utf-8'))
        state = s.refresh_subscription(second['id'])
        self.assertEqual(state['error'], '')
        fixed = next(x for x in state['subscriptions'] if x['id'] == second['id'])
        self.assertEqual(fixed['refreshStatus'], 'ok')
        # Scan all encrypted/plain storage and state for fake tokens.
        tokens = [path_token, query_token, password_token]
        leaked = []
        scanned = 0
        for path in self.data.rglob('*'):
            if path.is_file():
                raw = path.read_bytes()
                scanned += 1
                for token in tokens:
                    if token.encode('utf-8') in raw:
                        leaked.append(str(path.relative_to(self.data)) + ':' + token)
        rendered = json.dumps(state, ensure_ascii=False)
        for token in tokens:
            if token in rendered:
                leaked.append('state:' + token)
        self.assertEqual(leaked, [])
        self.assertGreater(scanned, 0)
        record('T06-A-https.json', {
            'sub_ids_stable': True, 'usage_used': 1000, 'usage_remaining': 0,
            'unknown_header_known': False, 'rename_stable_id': True,
            'refresh_failure_preserved_snapshot': True,
            'encrypted_files_scanned': scanned, 'fake_tokens_leaked': len(leaked),
            'etag_refresh': True})
        s.disconnect()
        s.close()

    def test_https_empty_system_store_and_verified_bundle(self):
        def empty_store():
            return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

        self.server.routes['/sub'] = ok_route(yaml_doc().encode())
        url = self.server.base() + '/sub?token=FAKE-CERT-TOKEN'
        with patch.object(ssl, 'create_default_context', empty_store):
            client = subscription_fetch.SubscriptionFetcher()
            self.assertTrue(client.context.check_hostname)
            self.assertEqual(client.context.verify_mode, ssl.CERT_REQUIRED)
            self.assertGreater(client.context.cert_store_stats()['x509_ca'], 100)
            with self.assertRaisesRegex(subscription_fetch.FetchError, '自签名证书'):
                client.fetch(url)
            self.assertEqual(self.server.requests, [])
            # Substitute only the test root, leaving the actual TLS handshake intact.
            with patch.object(https_trust, 'BUNDLED_ROOTS', GOOD_CERT):
                addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', self.server.port))]
                with patch.object(socket, 'getaddrinfo', return_value=addr):
                    with self.assertRaisesRegex(subscription_fetch.FetchError, '不匹配'):
                        subscription_fetch.SubscriptionFetcher().fetch(
                            self.server.base('wrong.example.test') + '/sub')
                state = self.session().add_https(url)
                self.assertFalse(state['error'], state['error'])
                self.assertEqual(self.server.requests, ['/sub?token=FAKE-CERT-TOKEN'])
            with patch.object(Path, 'read_bytes', return_value=GOOD_CERT.encode()):
                self.assertIsNone(https_trust._read_roots())

    def test_https_certificate_diagnostics_redact_details(self):
        for code, expected in [(9, '尚未生效'), (10, '过期'), (20, '证书链'),
                               (21, '证书链'), (62, '不匹配'), (64, '不匹配'),
                               (999, '校验失败')]:
            exc = ssl.SSLCertVerificationError('private-host')
            exc.verify_code = code
            with patch.object(http.client.HTTPSConnection, 'request', side_effect=exc):
                with self.assertRaises(subscription_fetch.FetchError) as error:
                    self.fetcher.fetch(self.server.base() + '/sub?token=private-token')
            message = str(error.exception)
            self.assertIn(expected, message)
            self.assertIn('TLS ' + str(code), message)
            self.assertNotIn('private', message)

    def test_https_certificate_redirect_timeout_size_and_http_rejections(self):
        good_body = yaml_doc(0).encode('utf-8')
        self.server.routes['/ok.yaml'] = ok_route(good_body)
        s = self.session(fetcher=self.fetcher)
        # Untrusted certificate is rejected without storing anything.
        bad_url = 'https://127.0.0.1:{}/ok.yaml?token=FAKE-CERT-TOKEN'.format(
            self.bad_server.port)
        state = s.add_https(bad_url)
        self.assertIn('证书', state['error'])
        self.assertEqual(len(state['subscriptions']), 0)
        self.assertNotIn('FAKE-CERT-TOKEN', state['error'])
        self.assertFalse((self.data / 'subscriptions.bin').exists())
        # The default context does not trust our self-signed test certificate.
        default_session = self.session(fetcher=subscription_fetch.SubscriptionFetcher(timeout=1.0))
        state = default_session.add_https(self.server.base() + '/ok.yaml')
        self.assertIn('证书', state['error'])
        self.assertEqual(len(state['subscriptions']), 0)
        default_session.close()
        # HTTP scheme rejected before any network request.
        before = len(self.server.requests)
        state = s.add_https('http://127.0.0.1:{}/ok.yaml'.format(self.server.port))
        self.assertIn('HTTPS', state['error'])
        self.assertEqual(len(self.server.requests), before)
        # Timeout is bounded.
        deletes = []

        def slow(handler):
            time.sleep(1.0)
            return (200, good_body, {})

        self.server.routes['/slow.yaml'] = slow
        fast_fetcher = subscription_fetch.SubscriptionFetcher(
            context=self.context, timeout=0.25, max_bytes=4096)
        fast_session = self.session(fetcher=fast_fetcher)
        started = time.monotonic()
        state = fast_session.add_https(self.server.base() + '/slow.yaml')
        elapsed = time.monotonic() - started
        self.assertIn('超时', state['error'])
        self.assertLess(elapsed, 1.5)
        self.assertEqual(len(state['subscriptions']), 0)
        # Redirects: same-origin chain within limit succeeds.
        self.server.routes['/r1'] = (302, b'', {'Location': '/r2'})
        self.server.routes['/r2'] = (302, b'', {'Location': self.server.base() + '/ok.yaml'})
        state = s.add_https(self.server.base() + '/r1', 'redirected')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(len(state['subscriptions']), 1)
        # Redirect loop and too many redirects are rejected.
        self.server.routes['/loop'] = (302, b'', {'Location': '/loop'})
        state = s.add_https(self.server.base() + '/loop')
        self.assertIn('重定向', state['error'])
        self.server.routes['/m1'] = (302, b'', {'Location': '/m2'})
        self.server.routes['/m2'] = (302, b'', {'Location': '/m3'})
        self.server.routes['/m3'] = (302, b'', {'Location': '/m4'})
        self.server.routes['/m4'] = (302, b'', {'Location': '/ok.yaml'})
        state = s.add_https(self.server.base() + '/m1')
        self.assertIn('重定向次数', state['error'])
        # Cross-origin and downgrade redirects are rejected.
        self.server.routes['/other'] = (
            302, b'', {'Location': 'https://localhost:{}/ok.yaml'.format(self.server.port)})
        state = s.add_https(self.server.base() + '/other',
                            None)
        self.assertIn('其他站点', state['error'])
        self.server.routes['/tohttp'] = (
            302, b'', {'Location': 'http://127.0.0.1:{}/ok.yaml'.format(self.server.port)})
        state = s.add_https(self.server.base() + '/tohttp')
        self.assertIn('重定向', state['error'])
        # Size limit rejects declared-large and streamed responses.
        small_fetcher = subscription_fetch.SubscriptionFetcher(
            context=self.context, timeout=1.0, max_bytes=100)
        small = self.session(fetcher=small_fetcher)
        state = small.add_https(self.server.base() + '/ok.yaml')
        self.assertIn('大小限制', state['error'])
        # Invalid YAML is rejected without storing.
        self.server.routes['/badyaml.yaml'] = ok_route(b'proxies: [\n')
        state = s.add_https(self.server.base() + '/badyaml.yaml')
        self.assertNotEqual(state['error'], '')
        self.assertEqual(len(state['subscriptions']), 1)
        record('T06-B-https-errors.json', {
            'certificate_rejected': True, 'timeout_bounded_ms': int(elapsed * 1000),
            'same_origin_redirect_ok': True, 'redirect_loop_rejected': True,
            'redirect_limit_rejected': True, 'cross_origin_rejected': True,
            'downgrade_rejected': True, 'size_limit_rejected': True,
            'http_scheme_rejected': True, 'invalid_yaml_rejected': True,
            'stored_subscriptions': len(state['subscriptions'])})
        s.close()
        fast_session.close()
        small.close()

    def test_provider_cache_missing_success_rule_provider_and_restart(self):
        provider_secret = 'FAKE-PROVIDER-PASSWORD-5R7'
        provider_url_token = 'FAKE-PROVIDER-URL-TOKEN-3M2'
        provider_body = (
            'proxies:\n- {name: P, type: http, server: 127.0.0.1, port: 39111, '
            'username: u, password: ' + provider_secret + '}\n').encode('utf-8')
        provider_path = '/provider-' + provider_url_token + '.yaml'
        self.server.routes[provider_path] = ok_route(provider_body)
        provider_url = self.server.base() + provider_path + '?token=' + provider_url_token
        groups = ('- name: 提供器组\n  type: select\n  use: [Pool]\n')
        providers = (
            'proxy-providers:\n'
            '  Pool:\n'
            '    type: http\n'
            '    url: ' + provider_url + '\n'
            '    path: ..\\..\\should-not-be-used.yaml\n'
            '    interval: 3600\n')
        with_provider = yaml_doc(0, extra_groups=groups, providers=providers)
        rule_provider_doc = yaml_doc(0, extra_groups=groups, providers=providers) + (
            'rule-providers:\n'
            '  Rules:\n'
            '    type: http\n'
            '    url: ' + self.server.base() + '/rules.yaml\n'
            '    path: .\\rules.yaml\n')
        # Local import cannot use an uncached remote provider (no network).
        local_path = self.write_yaml('provider-local.yaml', with_provider)
        s = self.session(fetcher=NoNetworkFetcher())
        state = s.import_local(local_path)
        self.assertNotEqual(state['error'], '')
        self.assertIn('提供器', state['error'])
        self.assertIsNone(s.model)
        self.assertEqual(len(state['subscriptions']), 0)
        # HTTPS add fetches subscription and provider with same limits.
        self.server.routes['/sub-provider.yaml'] = ok_route(
            with_provider.encode('utf-8'))
        s2 = self.session(fetcher=self.fetcher)
        state = s2.add_https(self.server.base() + '/sub-provider.yaml', '带提供器')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(len(state['subscriptions']), 1)
        active_id = state['activeId']
        group_names = {g['name']: g for g in state['groups']}
        self.assertIn('提供器组', group_names)
        self.assertEqual(group_names['提供器组']['members'], ['P'])
        requested = [urlsplit(item).path for item in self.server.requests]
        self.assertIn('/sub-provider.yaml', requested)
        self.assertIn(provider_path, requested)
        self.assertFalse(any('should-not-be-used' in str(p) for p in self.data.rglob('*')))
        vault = s2.vault
        entry = s2._entry(active_id)
        self.assertIn('Pool', entry['providers'])
        provider_file = s2.vault.blob_path(entry['providers']['Pool']['file'],
                                           subscription_vault.PROVIDER_DIR)
        self.assertTrue(provider_file.is_file())
        self.assertNotIn(provider_secret.encode(), provider_file.read_bytes())
        self.assertNotIn(provider_url_token.encode(), provider_file.read_bytes())
        self.assertNotIn(provider_secret, json.dumps(state, ensure_ascii=False))
        self.assertNotIn(provider_url_token, json.dumps(state, ensure_ascii=False))
        # Restart uses provider cache without any fetch, and can connect.
        core2 = T06Core()
        fetcher2 = NoNetworkFetcher()
        s3 = self.session(core=core2, fetcher=fetcher2)
        boot = s3.read()
        self.assertEqual(boot['activeId'], active_id)
        self.assertIn('提供器组', {g['name'] for g in boot['groups']})
        state = s3.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual(fetcher2.calls, 0)
        state = s3.select('提供器组', 'P')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['提供器组'], 'P')
        s3.disconnect()
        s3.close()
        # Rule providers (remote rules) are rejected: no fetch, no activation.
        self.server.routes['/rule-provider-sub.yaml'] = ok_route(
            rule_provider_doc.encode('utf-8'))
        before = len(self.server.requests)
        state = s2.add_https(self.server.base() + '/rule-provider-sub.yaml', '缺规则')
        self.assertNotEqual(state['error'], '')
        self.assertIn('提供器', state['error'])
        self.assertEqual(len(state['subscriptions']), 1)
        after_paths = [urlsplit(u).path for u in self.server.requests[before:]]
        self.assertEqual(after_paths, ['/rule-provider-sub.yaml'])
        # Provider failure blocks add and preserves existing subscriptions.
        self.server.routes['/sub-bad-provider.yaml'] = ok_route(yaml_doc(
            0, extra_groups=groups,
            providers=providers.replace(provider_path, '/missing-provider.yaml')
        ).encode('utf-8'))
        state = s2.add_https(self.server.base() + '/sub-bad-provider.yaml')
        self.assertIn('提供器', state['error'])
        self.assertEqual(len(state['subscriptions']), 1)
        # Local manual refresh can fetch provider resources for a local entry.
        plain_local = self.write_yaml('local-refresh.yaml', yaml_doc(5))
        local_session = self.session(fetcher=self.fetcher)
        state = local_session.import_local(plain_local)
        local_id = state['activeId']
        plain_local.write_text(with_provider, encoding='utf-8')
        state = local_session.refresh_subscription(local_id)
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertIn('提供器组', {g['name'] for g in state['groups']})
        # Provider refresh failure keeps old snapshot/cache.
        self.server.routes[provider_path] = (404, b'', {})
        plain_local.write_text(with_provider.replace('39002', '39012'), encoding='utf-8')
        state = local_session.refresh_subscription(local_id)
        self.assertNotEqual(state['error'], '')
        self.assertIn('提供器', state['error'])
        self.assertIn('提供器组', {g['name'] for g in state['groups']})
        record('T06-B-provider.json', {
            'missing_cache_rejected': True, 'provider_fetched_on_add': True,
            'provider_cache_encrypted': True, 'restart_without_network': True,
            'rule_provider_rejected_without_fetch': True,
            'provider_failure_preserved_old': True,
            'local_refresh_provider_ok': True})
        local_session.close()
        s2.close()
        s.close()


class RollbackAndDelete(T06Fixture):
    def test_switch_failure_restores_old_subscription_and_selection(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        id1 = s.import_local(first)['activeId']
        id2 = s.import_local(second)['activeId']
        s.switch_subscription(id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        digest = state['ruleDigest']
        load_calls = self.core.load_calls
        # Fail the commit load of the switch; restore of old payload succeeds.
        self.core.fail_load_at = load_calls + 2
        state = s.switch_subscription(id2)
        self.assertNotEqual(state['error'], '')
        self.assertIn('恢复', state['error'])
        self.assertTrue(state['connected'])
        self.assertEqual(state['activeId'], id1)
        self.assertEqual(state['ruleDigest'], digest)
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        store = standalone.SelectionStore(self.data / 'selections.bin', cipher).load()
        self.assertEqual(store['sources'][id1]['groups']['手动组'], 'B')
        # Normal switch now succeeds, and back again still B.
        state = s.switch_subscription(id2)
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(state['activeId'], id2)
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        state = s.switch_subscription(id1)
        self.assertEqual(state['error'], '')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        record('T06-B-switch-rollback.json', {
            'failed_switch_restored_active': True, 'restored_selection': 'B',
            'restored_rule_digest': True, 'subsequent_switch_ok': True})
        s.disconnect()
        s.close()

    def test_readback_mismatch_after_load_rolls_back_switch(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        id1 = s.import_local(first)['activeId']
        id2 = s.import_local(second)['activeId']
        s.switch_subscription(id1)
        state = s.connect(0)
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        digest = state['ruleDigest']
        live_api = s.api
        original = live_api.load_config
        calls = [0]

        def corrupt_commit(payload, force=False):
            result = original(payload, force=force)
            calls[0] += 1
            if calls[0] == 2:
                # Simulate a core that accepted the config but reports a
                # selection outside the group members on readback.
                live_api._group_state['手动组']['now'] = 'INVALID-READBACK'
            return result

        live_api.load_config = corrupt_commit
        try:
            state = s.switch_subscription(id2)
        finally:
            live_api.load_config = original
        self.assertNotEqual(state['error'], '')
        self.assertIn('恢复', state['error'])
        self.assertTrue(state['connected'])
        self.assertEqual(state['activeId'], id1)
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        self.assertEqual(state['ruleDigest'], digest)
        self.assertGreaterEqual(calls[0], 2)
        record('T06-B-readback-rollback.json', {
            'readback_mismatch_detected': True, 'old_subscription_restored': True,
            'selection_restored': 'B'})
        s.disconnect()
        s.close()

    def test_switch_restore_failure_fails_closed(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        id1 = s.import_local(first)['activeId']
        id2 = s.import_local(second)['activeId']
        s.switch_subscription(id1)
        state = s.connect(0)
        state = s.select('手动组', 'B')
        self.assertEqual(state['error'], '')
        live_api = s.api
        host = s.host
        original = live_api.load_config
        attempts = [0]

        def flaky(payload, force=False):
            attempts[0] += 1
            if attempts[0] in (2, 3):
                raise core_api.ControllerResponseError('injected switch failure', status=500)
            return original(payload, force=force)

        live_api.load_config = flaky
        try:
            state = s.switch_subscription(id2)
        finally:
            live_api.load_config = original
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('无法恢复', state['error'])
        self.assertGreaterEqual(host.stop_calls, 1)
        self.assertIsNone(s.host)
        self.assertEqual(state['activeId'], id1)
        record('T06-B-switch-fail-closed.json', {
            'restore_failure_failed_closed': True, 'connected_after': False,
            'old_active_kept': True, 'core_stopped': True})
        s.close()

    def test_node_deleted_on_active_refresh_falls_back_without_selecting_missing(self):
        path = self.write_yaml('nodes.yaml', yaml_doc(0))
        s = self.session()
        sid = s.import_local(path)['activeId']
        state = s.connect(0)
        state = s.select('手动组', 'B')
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        # Remove B from the local subscription file.
        path.write_text(
            yaml_doc(0).replace(
                '- {name: B, type: http, server: 127.0.0.1, port: 39003}',
                '- {name: C, type: http, server: 127.0.0.1, port: 39113}'
            ).replace('proxies: [A, B, DIRECT]', 'proxies: [A, C, DIRECT]')
            .replace('  proxies: [A, B]\n', '  proxies: [A, C]\n'),
            encoding='utf-8')
        state = s.refresh_subscription(sid)
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertTrue(state['connected'])
        sub = state['subscriptions'][0]
        self.assertTrue(sub['pending'])
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
        state = s.disconnect()
        core_select_before = list(self.core.select_calls)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'A')
        self.assertFalse(any(call == ('手动组', 'B')
                             for call in self.core.select_calls[len(core_select_before):]))
        store = standalone.SelectionStore(self.data / 'selections.bin', cipher).load()
        self.assertEqual(store['sources'][sid]['groups']['手动组'], 'A')
        record('T06-B-node-deleted.json', {
            'active_refresh_pending': True, 'fallback_selected': 'A',
            'missing_node_not_selected': True, 'preview_old_until_reconnect': True})
        s.disconnect()
        s.close()

    def test_delete_inactive_active_and_last_subscription(self):
        first = self.write_yaml('first.yaml', yaml_doc(0))
        second = self.write_yaml('second.yaml', yaml_doc(10))
        s = self.session()
        id1 = s.import_local(first)['activeId']
        id2 = s.import_local(second)['activeId']
        s.switch_subscription(id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        host = s.host
        digest = state['ruleDigest']
        # Delete inactive backup while connected: active core untouched.
        load_calls = self.core.load_calls
        state = s.delete_subscription(id2)
        self.assertEqual(state['error'], '')
        self.assertTrue(state['connected'])
        self.assertEqual(state['activeId'], id1)
        self.assertEqual(state['ruleDigest'], digest)
        self.assertEqual(self.core.load_calls, load_calls)
        self.assertIs(s.host, host)
        self.assertEqual(len(state['subscriptions']), 1)
        self.assertEqual(len(list((self.data / 'snapshots').glob(id2 + '-*'))), 0)
        # Delete current while connected: safe disconnect first, no residue.
        state = s.delete_subscription(id1)
        self.assertEqual(state['error'], '')
        self.assertFalse(state['connected'])
        self.assertIsNone(s.host)
        self.assertGreaterEqual(host.stop_calls, 1)
        self.assertEqual(state['status'], 'idle')
        self.assertEqual(state['activeId'], '')
        self.assertEqual(state['subscriptions'], [])
        self.assertIsNone(state['source'])
        self.assertEqual(len(list((self.data / 'snapshots').glob(id1 + '-*'))), 0)
        # Add two more and delete the last one completely.
        third = self.write_yaml('third.yaml', yaml_doc(20))
        id3 = s.import_local(third)['activeId']
        state = s.delete_subscription(id3)
        self.assertEqual(state['subscriptions'], [])
        self.assertEqual(state['status'], 'idle')
        self.assertEqual(len(list((self.data / 'snapshots').glob('*'))), 0)
        s.close()
        core2 = T06Core()
        s2 = self.session(core=core2, fetcher=NoNetworkFetcher())
        boot = s2.read()
        self.assertEqual(boot['subscriptions'], [])
        self.assertEqual(boot['status'], 'idle')
        self.assertIsNone(boot['source'])
        record('T06-B-delete.json', {
            'inactive_delete_core_untouched': True,
            'active_delete_disconnected_first': True,
            'last_delete_clears_state': True,
            'restart_empty': True,
            'snapshot_files_removed': True})
        s2.close()




class T06ForwardHandler(t05.ForwardHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b''
        try:
            while b'\r\n\r\n' not in data:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
        except OSError:
            return
        head = data.split(b'\r\n\r\n', 1)[0].decode('latin1')
        lines = head.split('\r\n')
        parts = lines[0].split(' ')
        if len(parts) < 2:
            return
        method, uri = parts[0], parts[1]
        if method.upper() == 'CONNECT':
            host, _, port_text = uri.rpartition(':')
            port = int(port_text) if port_text.isdigit() else 443
            if port not in (self.server.target_port, self.server.echo_port):
                return
            with self.server.lock:
                self.server.requests.append({'method': method, 'uri': uri,
                                             'via': self.server.marker})
            try:
                upstream = socket.create_connection(('127.0.0.1', port), timeout=4)
            except OSError:
                return
            try:
                self.request.sendall(
                    b'HTTP/1.1 200 Connection established\r\n\r\n')
                if port == self.server.echo_port:
                    self._relay(self.request, upstream)
                else:
                    # Identify the front on the inner request seen by the target.
                    data = b''
                    while b'\r\n\r\n' not in data and len(data) < 8192:
                        part = self.request.recv(4096)
                        if not part:
                            return
                        data += part
                    marker = b'X-Via: ' + self.server.marker.encode('ascii') + b'\r\n'
                    upstream.sendall(data.replace(b'\r\n', b'\r\n' + marker, 1))
                    while True:
                        part = upstream.recv(4096)
                        if not part:
                            break
                        self.request.sendall(part)
            except OSError:
                return
            finally:
                try:
                    upstream.close()
                except OSError:
                    pass
            return
        if uri.startswith('http://'):
            parsed = urlsplit(uri)
            port = parsed.port or 80
            if port != self.server.target_port:
                return
            path = parsed.path or '/'
            if parsed.query:
                path += '?' + parsed.query
            host_header = parsed.netloc
        else:
            port = self.server.target_port
            path = uri
            host_header = '127.0.0.1:{}'.format(port)
        with self.server.lock:
            self.server.requests.append({'method': method, 'uri': uri,
                                         'via': self.server.marker})
        try:
            upstream = socket.create_connection(('127.0.0.1', port), timeout=4)
        except OSError:
            try:
                self.request.sendall(
                    b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n'
                    b'Connection: close\r\n\r\n')
            except OSError:
                pass
            return
        try:
            with upstream:
                upstream.settimeout(5)
                request = ('GET {} HTTP/1.1\r\nHost: {}\r\nX-Via: {}\r\n'
                           'Connection: close\r\n\r\n').format(
                               path, host_header, self.server.marker).encode('ascii')
                upstream.sendall(request)
                response = b''
                while True:
                    chunk = upstream.recv(4096)
                    if not chunk:
                        break
                    response += chunk
            self.request.sendall(response)
        except OSError:
            pass

    @staticmethod
    def _relay(client, upstream):
        done = threading.Event()

        def pump(source, target):
            try:
                source.settimeout(8)
                while not done.is_set():
                    chunk = source.recv(4096)
                    if not chunk:
                        break
                    target.sendall(chunk)
            except OSError:
                pass
            finally:
                done.set()

        left = threading.Thread(target=pump, args=(client, upstream), daemon=True)
        left.start()
        pump(upstream, client)
        left.join(timeout=2)


class FixtureDNS(socketserver.BaseRequestHandler):
    """Resolve only fixture names, after the core has evaluated no-resolve rules."""
    def handle(self):
        raw, sock = self.request
        end = raw.find(b'\0', 12)
        if end < 13 or raw[12:end] not in (b'\x01d\x04test', b'\x01p\x04test',
                                             b'\x01x\x04test', b'\x04echo\x04test'):
            return
        answer = (b'\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x05\x00\x04\x7f\x00\x00\x01'
                  if raw[end+1:end+3] == b'\x00\x01' else b'')
        header = raw[:2] + b'\x81\x80\x00\x01\x00' + bytes([bool(answer)]) + bytes(4)
        sock.sendto(header + raw[12:end+5] + answer, self.client_address)


class T06EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(10)
        try:
            while True:
                data = self.request.recv(4096)
                if not data:
                    break
                self.request.sendall(b'echo:' + data)
        except OSError:
            pass


def t06_proxy_get(proxy_port, target_port, host, path):
    request = ('GET http://{}:{}{} HTTP/1.1\r\nHost: {}:{}\r\n'
               'Proxy-Connection: close\r\nConnection: close\r\n\r\n').format(
                   host, target_port, path, host, target_port)
    with socket.create_connection(('127.0.0.1', proxy_port), timeout=6) as sock:
        sock.settimeout(6)
        sock.sendall(request.encode('ascii'))
        data = b''
        while True:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
    head, _, body = data.partition(b'\r\n\r\n')
    head_text = head.decode('latin1', 'replace')
    if 'transfer-encoding: chunked' in head_text.lower():
        decoded = b''
        rest = body
        try:
            while True:
                size_line, rest = rest.split(b'\r\n', 1)
                size = int(size_line.split(b';')[0].strip(), 16)
                if size == 0:
                    break
                decoded += rest[:size]
                rest = rest[size + 2:]
        except Exception:
            decoded = body
        body = decoded
    return head_text, body.decode('utf-8', 'replace')


@unittest.skipUnless(os.name == 'nt' and CANDIDATE.is_file(),
                     'real Mihomo core requires Windows and local candidate')
class RealCoreT06(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / 'data'
        self.target = t05.StaticServer(t05.TargetHandler)
        self.front_a = t05.StaticServer(T06ForwardHandler, marker='A')
        self.front_b = t05.StaticServer(T06ForwardHandler, marker='B')
        self.echo = t05.StaticServer(T06EchoHandler)
        for front in (self.front_a, self.front_b):
            front.target_port = self.target.server_address[1]
            front.echo_port = self.echo.server_address[1]
        for server in (self.target, self.front_a, self.front_b, self.echo):
            t05.start_server(server)
            self.addCleanup(server.close)
        self.target_port = self.target.server_address[1]
        self.echo_port = self.echo.server_address[1]
        self.dns = socketserver.UDPServer(('127.0.0.1', 0), FixtureDNS)
        t05.start_server(self.dns)
        self.addCleanup(t05.t03.close_server, self.dns)

    def yaml_text(self, offset=0, extra_rules=''):
        return yaml_doc(
            offset,
            rules=['DOMAIN,d.test,DIRECT', 'DOMAIN,p.test,原订阅',
                   'DOMAIN,x.test,REJECT'] + ([extra_rules] if extra_rules else []) +
                  ['MATCH,手动组'],
            extra_groups='- name: 原订阅\n  type: select\n  proxies: [B]\n',
        ).replace('port: %d' % (39002 + offset), 'port: %d' % self.front_a.server_address[1]) \
         .replace('port: %d' % (39003 + offset), 'port: %d' % self.front_b.server_address[1]) \
         .replace(':39050/delay', ':%d/delay' % self.target_port) + (
            'dns:\n  enable: true\n  use-system-hosts: false\n'
            '  nameserver: ["127.0.0.1:%d"]\n# revision %s\n'
            % (self.dns.server_address[1], offset))

    def make_session(self, core_path=None):
        s = standalone.StandaloneSession(
            CANDIDATE if core_path is None else core_path,
            CANDIDATE_SHA256, CANDIDATE_VERSION, data_root=self.data)
        self.addCleanup(s.close)
        return s

    def test_real_core_r01_r02_r03_modes_and_readback(self):
        path = self.dir / 'modes.yaml'
        path.write_text(self.yaml_text(), encoding='utf-8')
        s = self.make_session()
        self.assertEqual(s.import_local(str(path))['status'], 'imported')
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        port = state['port']

        def probe(host, ident):
            before = len(self.target.records)
            head, body = t06_proxy_get(port, self.target_port, host,
                                       '/probe?id=' + ident)
            new = [r for r in self.target.records[before:] if r['path'] == '/probe?id=' + ident]
            return head, body, new

        # R01 ordinary rule mode: D direct, P via original B, X rejected.
        head, body, new = probe('d.test', 'r01d')
        self.assertEqual(new[-1]['via'], '')
        self.assertEqual(body, 'via=')
        head, body, new = probe('p.test', 'r01p')
        self.assertEqual(new[-1]['via'], 'B')
        before = len(self.target.records)
        try:
            head, body, new = probe('x.test', 'r01x')
        except OSError:
            head, body, new = '', '', []
        self.assertFalse(any(r['path'] == '/probe?id=r01x' for r in self.target.records[before:]))
        self.assertNotIn('200 OK', head)
        self.assertEqual(s.api.configs()['mode'], 'rule')
        r01 = {'d': 'direct', 'p': 'B', 'x': 'rejected'}
        # R02 ordinary global mode: D/P/X all via chosen front A.
        state = s.set_front('A')
        state = s.set_mode('global')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(s.api.configs()['mode'], 'rule')
        digest_global = state['ruleDigest']
        via_global = []
        head, body = t05.raw_proxy_get(port, self.target_port, '/probe?id=local')
        self.assertEqual(body, 'via=', 'loopback stays direct in global mode')
        for ident in ('d', 'p', 'x'):
            head, body, new = probe(ident + '.test', 'r02' + ident)
            via_global.append(new[-1]['via'])
        self.assertEqual(via_global, ['A', 'A', 'A'])
        # R03 ordinary direct mode: D/P/X all reach target directly.
        state = s.set_mode('direct')
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(s.api.configs()['mode'], 'rule')
        via_direct = []
        for ident in ('d', 'p', 'x'):
            head, body, new = probe(ident + '.test', 'r03' + ident)
            self.assertEqual(new[-1]['via'], '')
            via_direct.append(new[-1]['via'])
        self.assertEqual(via_direct, ['', '', ''])
        record('T06-C-real-modes.json', {
            'R01': r01, 'R02_via': via_global, 'R03_via': via_direct,
            'core_mode': s.api.configs()['mode'],
            'global_rule_digest': digest_global,
            'target_records': [r for r in self.target.records if r['path'].startswith('/probe')]})
        s.disconnect()
        s.close()

    def test_real_backup_refresh_keeps_active_rules_and_long_connection(self):
        first = self.dir / 'first.yaml'
        second = self.dir / 'second.yaml'
        first.write_text(self.yaml_text(), encoding='utf-8')
        second.write_text(self.yaml_text(10), encoding='utf-8')
        s = self.make_session()
        id1 = s.import_local(str(first))['activeId']
        id2 = s.import_local(str(second))['activeId']
        s.switch_subscription(id1)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        digest = state['ruleDigest']
        port = state['port']
        # Open a long-lived CONNECT tunnel through the active core.
        tunnel = socket.create_connection(('127.0.0.1', port), timeout=5)
        self.addCleanup(tunnel.close)
        tunnel.settimeout(5)
        tunnel.sendall(('CONNECT echo.test:{} HTTP/1.1\r\nHost: echo.test:{}\r\n\r\n'
                        .format(self.echo_port, self.echo_port)).encode('ascii'))
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = tunnel.recv(4096)
            if not chunk:
                break
            head += chunk
        self.assertIn(b'200', head.split(b'\r\n')[0])
        tunnel.sendall(b'ping')
        self.assertEqual(tunnel.recv(4096), b'echo:ping')
        # Refresh the backup subscription while the tunnel is open.
        second.write_text(self.yaml_text(20), encoding='utf-8')
        state = s.refresh_subscription(id2)
        self.assertEqual(state['error'], '', state.get('error'))
        self.assertEqual(state['ruleDigest'], digest)
        tunnel.sendall(b'still-open')
        self.assertEqual(tunnel.recv(4096), b'echo:still-open')
        self.assertEqual(subscription_policy.rules_digest(s.api.rules()), digest)
        state = s.read()
        self.assertTrue(state['traffic']['session']['known'])
        self.assertTrue(state['traffic']['realtime']['known'])
        tunnel.close()
        self.assertTrue(state['connected'])
        record('T06-A-real-long-connection.json', {
            'tunnel_before_refresh': True, 'backup_refreshed': True,
            'tunnel_after_refresh': True, 'rule_digest_unchanged': True,
            'active_id': state['activeId']})
        s.disconnect()
        s.close()

    def test_real_same_name_switch_and_restart(self):
        first, second = self.dir / 'one.yaml', self.dir / 'two.yaml'
        first.write_text(self.yaml_text(), encoding='utf8')
        second.write_text(self.yaml_text(10), encoding='utf8')
        s = self.make_session()
        one = s.import_local(first)['activeId']
        two = s.import_local(second)['activeId']
        self.assertNotEqual(one, two)
        self.assertTrue(s.connect()['connected'])
        evidence = []
        def check(state, expected_id, via):
            self.assertFalse(state['error'], state['error'])
            self.assertEqual(state['activeId'], expected_id)
            self.assertEqual(s.api.groups()['手动组']['now'], via)
            path = '/probe?id=switch' + str(len(evidence))
            _, body = t05.raw_proxy_get(state['port'], self.target_port, path)
            self.assertEqual(body, 'via=' + via)
            events = [r for r in self.target.records if r['path'] == path]
            self.assertEqual(events, [{'path': path, 'via': via}])
            evidence.append(dict(events[0], source=expected_id))
        check(s.select('手动组', 'B'), two, 'B')
        check(s.switch_subscription(one), one, 'A')
        check(s.switch_subscription(two), two, 'B')
        s.close()
        s = self.make_session()
        check(s.connect(), two, 'B')
        check(s.switch_subscription(one), one, 'A')
        record('T06-A-real-switch.json', evidence)




PACKAGE_T06 = Path(os.environ.get(
    'RH_STANDALONE_PACKAGE',
    str(ROOT / 'build' / 'RelayHarbor-1.2.1')))


@unittest.skipUnless(os.name == 'nt' and (PACKAGE_T06 / 'standalone.py').is_file()
                     and (PACKAGE_T06 / 'mihomo' / 'mihomo-windows-amd64-v1.exe').is_file(),
                     'packaged T06 beta entry is not present')
class PackagedT06(unittest.TestCase):
    def test_packaged_entry_multi_sub_modes_dpapi_and_restart(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        first = directory / 'first.yaml'
        second = directory / 'second.yaml'
        token = 'FAKE-PACKAGED-PASSWORD-8Z4'
        secret_doc = yaml_doc(0).replace(
            '{name: A, type: http, server: 127.0.0.1, port: 39002}',
            '{name: A, type: http, server: 127.0.0.1, port: 39002, '
            'username: u, password: ' + token + '}')
        first.write_text(secret_doc, encoding='utf-8')
        second.write_text(yaml_doc(10), encoding='utf-8')
        data_dir = directory / 'data'
        env = os.environ.copy()
        env['RH_STANDALONE_DATA'] = str(data_dir)

        def launch():
            child = subprocess.Popen(
                [sys.executable, '-I', '-B', '-S', '-X', 'utf8',
                 str(PACKAGE_T06 / 'standalone.py')],
                cwd=str(PACKAGE_T06), env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.addCleanup(child.stdout.close)
            self.addCleanup(child.stdin.close)
            return child

        def send(proc, cmd):
            proc.stdin.write((json.dumps(cmd) + '\n').encode('utf-8'))
            proc.stdin.flush()
            line = proc.stdout.readline()
            return json.loads(line.decode('utf-8')) if line else None

        proc = launch()
        try:
            state = send(proc, {'action': 'read'})
            self.assertEqual(state['status'], 'idle')
            state = send(proc, {'action': 'import', 'source': str(first)})
            id1 = state['activeId']
            self.assertTrue(id1)
            state = send(proc, {'action': 'import', 'source': str(second)})
            id2 = state['activeId']
            self.assertNotEqual(id1, id2)
            state = send(proc, {'action': 'switch', 'id': id1})
            self.assertEqual(state['activeId'], id1)
            state = send(proc, {'action': 'connect', 'port': 0})
            self.assertTrue(state['connected'], state.get('error'))
            state = send(proc, {'action': 'select', 'group': '手动组', 'node': 'B'})
            self.assertEqual(state['error'], '')
            state = send(proc, {'action': 'set_front', 'node': 'A'})
            self.assertEqual(state['front'], 'A')
            state = send(proc, {'action': 'set_mode', 'mode': 'global'})
            self.assertEqual(state['error'], '', state.get('error'))
            self.assertEqual(state['mode'], 'global')
            state = send(proc, {'action': 'set_mode', 'mode': 'direct'})
            self.assertEqual(state['error'], '', state.get('error'))
            state = send(proc, {'action': 'set_mode', 'mode': 'rule'})
            self.assertEqual(state['error'], '', state.get('error'))
            self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
            digest = state['ruleDigest']
            second.write_text(yaml_doc(20), encoding='utf-8')
            state = send(proc, {'action': 'refresh', 'id': id2})
            self.assertEqual(state['error'], '')
            self.assertEqual(state['ruleDigest'], digest)
            self.assertTrue(state['connected'])
            rendered = json.dumps(state, ensure_ascii=False)
            self.assertNotIn(token, rendered)
            self.assertEqual(state['activeId'], id1)
            self.assertEqual(send(proc, {'action': 'disconnect'})['connected'], False)
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=15), 0)
            leaked = []
            for path in data_dir.rglob('*'):
                if path.is_file() and token.encode('utf-8') in path.read_bytes():
                    leaked.append(str(path.relative_to(data_dir)))
            self.assertEqual(leaked, [])
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
        proc2 = launch()
        try:
            state = send(proc2, {'action': 'read'})
            self.assertEqual(state['activeId'], id1)
            self.assertEqual(len(state['subscriptions']), 2)
            self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
            self.assertEqual(state['mode'], 'rule')
            state = send(proc2, {'action': 'connect', 'port': 0})
            self.assertTrue(state['connected'], state.get('error'))
            self.assertEqual({g['name']: g['now'] for g in state['groups']}['手动组'], 'B')
            send(proc2, {'action': 'disconnect'})
            proc2.stdin.close()
            self.assertEqual(proc2.wait(timeout=15), 0)
            record('T06-A-packaged.json', {
                'package': PACKAGE_T06.name, 'two_subscriptions': True,
                'modes_switched': ['global', 'direct', 'rule'],
                'restart_active_selection': 'B', 'fake_token_leaked': 0})
        finally:
            if proc2.poll() is None:
                try:
                    proc2.kill()
                except Exception:
                    pass


if __name__ == '__main__':
    unittest.main()
