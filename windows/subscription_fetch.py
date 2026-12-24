"""Constrained, user-triggered HTTPS subscription fetch. No background access.

All errors are sanitized: URLs, query tokens, headers and response bodies are
never included in exception text. Redirects are same-origin HTTPS only.
"""
import base64
from dataclasses import dataclass
from email.message import Message
import http.client
import re
import socket
import ssl
import time
import unicodedata
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

import https_trust

MAX_URL_LENGTH = 2048
DEFAULT_TIMEOUT = 10.0
MAX_BYTES = 4 * 1024 * 1024
MAX_REDIRECTS = 3


class FetchError(Exception):
    """Sanitized fetch failure safe for UI, logs and evidence."""


@dataclass(frozen=True)
class FetchResult:
    data: bytes
    usage: dict
    etag: str
    last_modified: str
    redirects: int
    title: str = ''


def _safe_title(value, urls):
    # Response metadata is untrusted and will be visible in multiple UI views.
    if not value or len(value) > 1024 or not value.isprintable():
        return ''
    value = unicodedata.normalize('NFKC', value).strip()
    value = re.sub(r'(?i)\.(?:ya?ml|json|conf|txt|clash)$', '', value).strip()
    if (not value or len(value) > 80 or not value.isprintable()
            or not any(c.isalnum() for c in value)
            or re.search(r'[/\\:@?#&=%<>"|]|\.\.|[a-zA-Z0-9_-]{24,}|[0-9a-fA-F]{16,}', value)
            or re.search(r'(?i)\b(?:token|secret|password|passwd|bearer|api[_-]?key)\b', value)
            or re.search(r'(?i)\b[a-z0-9-]+\.[a-z]{2,}\b', value)):
        return ''
    folded = value.casefold()
    for url in urls:
        parsed = urlsplit(url)
        for key, part in parse_qsl(parsed.query):
            if part and (len(part) >= 4 or key.lower() in ('token', 'key', 'auth', 'secret')):
                if part.casefold() in folded:
                    return ''
        if any(len(part) >= 8 and part.casefold() in folded for part in unquote(parsed.path).split('/')):
            return ''
    return value


def _header_text(value):
    # http.client exposes the original header octets as Latin-1.
    try:
        return value.encode('latin-1').decode('utf-8-sig')
    except UnicodeEncodeError:
        return value


def subscription_title(profile_title, disposition, urls):
    """Prefer Profile-Title, then RFC 5987 filename*, then filename."""
    if profile_title and len(profile_title) <= 2048:
        try:
            raw = profile_title.strip(' ')
            if raw.lower().startswith('base64:'):
                token = raw[7:].strip(' ')
                raw = base64.b64decode(token + '=' * (-len(token) % 4), altchars=b'-_',
                                       validate=True).decode('utf-8-sig')
            else:
                raw = _header_text(raw)
            title = _safe_title(raw, urls)
            if title:
                return title
        except ValueError:
            pass
    if not disposition or len(disposition) > 4096 or '\r' in disposition or '\n' in disposition:
        return ''
    try:
        message = Message()
        message['Content-Disposition'] = disposition
        params = message.get_params(header='content-disposition', failobj=[])
        plain = ''
        for key, value in params[1:]:
            if key != 'filename':
                continue
            if isinstance(value, tuple):
                charset, _, encoded = value
                if (charset or '').lower() in ('utf-8', 'utf8', 'us-ascii'):
                    try:
                        title = _safe_title(_header_text(encoded), urls)
                    except UnicodeDecodeError:
                        continue
                    if title:
                        return title
            elif not plain:
                plain = value
        return _safe_title(_header_text(unquote(plain, encoding='latin-1')), urls)
    except (ValueError, TypeError, IndexError):
        return ''


def unknown_usage():
    return {
        'known': False, 'upload': 0, 'download': 0, 'used': 0,
        'total': 0, 'remaining': 0, 'remainingKnown': False,
        'expire': 0, 'expireText': '',
    }


def _bounded_int(text):
    text = text.strip()
    if not text or len(text) > 20:
        return None
    digits = text[1:] if text.startswith('+') else text
    if not digits.isascii() or not digits.isdigit():
        return None
    value = int(text)
    if value < 0 or value > 10 ** 15:
        return None
    return value


def parse_subscription_userinfo(value):
    """Parse a provider usage header; missing or malformed fields stay unknown."""
    result = unknown_usage()
    if not isinstance(value, str) or not value.strip():
        return result
    numbers = {}
    for part in value.split(';'):
        key, sep, raw = part.partition('=')
        if not sep:
            continue
        key = key.strip().lower()
        if key not in ('upload', 'download', 'total', 'expire'):
            continue
        number = _bounded_int(raw)
        if number is not None:
            numbers[key] = number
    if not numbers:
        return result
    upload = numbers.get('upload', 0)
    download = numbers.get('download', 0)
    total = numbers.get('total', 0)
    expire = numbers.get('expire', 0)
    used = upload + download
    remaining_known = total > 0
    remaining = max(0, total - used) if remaining_known else 0
    expire_text = ''
    if expire > 0:
        try:
            expire_text = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(expire))
        except (OverflowError, OSError, ValueError):
            expire_text = ''
    return {
        'known': ('upload' in numbers or 'download' in numbers or 'total' in numbers),
        'upload': upload, 'download': download, 'used': used,
        'total': total, 'remaining': remaining, 'remainingKnown': remaining_known,
        'expire': expire, 'expireText': expire_text,
    }


def _validate_url(url):
    if not isinstance(url, str) or not url:
        raise FetchError('订阅地址无效。')
    if len(url) > MAX_URL_LENGTH:
        raise FetchError('订阅地址超过长度限制。')
    if any(ord(char) < 0x20 or ord(char) == 0x7f for char in url):
        raise FetchError('订阅地址包含无效字符。')
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise FetchError('订阅地址无效。') from None
    if parsed.scheme.lower() != 'https':
        raise FetchError('仅支持 HTTPS 订阅地址。')
    if parsed.username is not None or parsed.password is not None:
        raise FetchError('订阅地址不能包含用户名或密码。')
    host = parsed.hostname
    if not host:
        raise FetchError('订阅地址缺少主机名。')
    try:
        host_ascii = host.encode('idna').decode('ascii')
    except (UnicodeError, UnicodeDecodeError):
        raise FetchError('订阅地址主机名无效。') from None
    if not host_ascii or len(host_ascii) > 253:
        raise FetchError('订阅地址主机名无效。')
    try:
        port = parsed.port if parsed.port is not None else 443
    except ValueError:
        raise FetchError('订阅地址端口无效。') from None
    if not 1 <= port <= 65535:
        raise FetchError('订阅地址端口无效。')
    path = parsed.path or '/'
    if not path.startswith('/'):
        raise FetchError('订阅地址路径无效。')
    target = path + ('?' + parsed.query if parsed.query else '')
    origin = (host_ascii.lower(), port)
    return host_ascii, port, target, origin, parsed


def validate_https_url(url):
    """Public syntax check without any network access."""
    _validate_url(url)


def safe_display_url(url):
    """Host-only display; never includes path, query, fragment or credentials."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if not host:
            return 'HTTPS 订阅'
        port = parsed.port
        if port and port != 443:
            return 'https://{}:{}'.format(host, port)
        return 'https://{}'.format(host)
    except Exception:
        return 'HTTPS 订阅'


def _certificate_error(exc):
    # Never echo OpenSSL text, which may contain a host or certificate subject.
    code = getattr(exc, 'verify_code', None)
    if code in (9, 10):
        reason = ('证书尚未生效' if code == 9 else '证书已过期') + '，请核对系统时间'
    elif code in (62, 64):
        reason = '证书与访问地址不匹配'
    elif code in (18, 19):
        reason = '证书链含不受信任的自签名证书'
    elif code in (2, 20, 21):
        reason = ('无法建立可信证书链，请检查中间证书或网络拦截'
                  if https_trust.BUNDLED_ROOTS else '内置根证书缺失或损坏，请重新解压完整安装包')
    elif code == 23:
        reason = '证书已吊销'
    else:
        reason = '证书校验失败'
    suffix = '（TLS {}）'.format(code) if type(code) is int else ''
    return FetchError(reason + suffix + '。')


class SubscriptionFetcher:
    """One explicit HTTPS GET with bounded size, time and same-origin redirects."""

    def __init__(self, *, context=None, timeout=DEFAULT_TIMEOUT,
                 max_bytes=MAX_BYTES, max_redirects=MAX_REDIRECTS):
        if context is None:
            context = https_trust.client_context()
        self.context = context
        self.timeout = float(timeout)
        self.max_bytes = int(max_bytes)
        self.max_redirects = int(max_redirects)

    def fetch(self, url):
        validate_https_url(url)
        deadline = time.monotonic() + self.timeout
        visited = set()
        current = url
        redirects = 0
        while True:
            host, port, target, origin, _ = _validate_url(current)
            if current in visited:
                raise FetchError('订阅地址发生重定向循环。')
            visited.add(current)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise FetchError('订阅请求超时。')
            conn = http.client.HTTPSConnection(
                host, port, timeout=remaining, context=self.context)
            try:
                try:
                    conn.request('GET', target, headers={
                        # Providers often negotiate Clash YAML using the client product token.
                        'User-Agent': 'clash.meta/1.19.35 (RelayHarbor/1.0; Windows)',
                        'Accept': '*/*',
                        'Accept-Encoding': 'identity',
                        'Connection': 'close',
                    })
                    response = conn.getresponse()
                except ssl.SSLCertVerificationError as exc:
                    raise _certificate_error(exc) from None
                except ssl.SSLError:
                    raise FetchError('HTTPS 安全连接失败，未导入订阅。') from None
                except socket.timeout:
                    raise FetchError('订阅请求超时。') from None
                except (OSError, http.client.HTTPException):
                    raise FetchError('订阅下载失败，请检查本机网络和地址。') from None
                status = response.status
                if status in (301, 302, 303, 307, 308):
                    location = response.getheader('Location')
                    if not location or not location.strip():
                        raise FetchError('订阅重定向缺少目标地址。')
                    if redirects >= self.max_redirects:
                        raise FetchError('订阅重定向次数超过限制。')
                    try:
                        candidate = urljoin(current, location.strip())
                        _, _, _, new_origin, _ = _validate_url(candidate)
                    except (FetchError, ValueError):
                        raise FetchError('订阅重定向目标无效，已拒绝。') from None
                    if new_origin != origin:
                        raise FetchError('订阅重定向到其他站点，已拒绝。')
                    redirects += 1
                    current = candidate
                    continue
                if status != 200:
                    raise FetchError('订阅服务器返回 HTTP {}。'.format(status))
                encoding = (response.getheader('Content-Encoding') or '').strip().lower()
                if encoding not in ('', 'identity'):
                    raise FetchError('订阅服务器使用了不支持的压缩编码。')
                length = response.getheader('Content-Length')
                if length:
                    try:
                        declared = int(length.strip())
                    except ValueError:
                        raise FetchError('订阅响应长度无效。') from None
                    if declared < 0 or response.chunked:
                        raise FetchError('订阅响应长度无效。')
                    if declared > self.max_bytes:
                        raise FetchError('订阅内容超过大小限制。')
                data = bytearray()
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise FetchError('订阅请求超时。')
                    try:
                        if conn.sock is not None:
                            conn.sock.settimeout(remaining)
                    except OSError:
                        pass
                    try:
                        chunk = response.read1(
                            min(65536, self.max_bytes + 1 - len(data)))
                    except ssl.SSLError:
                        raise FetchError('HTTPS 安全连接失败，未导入订阅。') from None
                    except socket.timeout:
                        raise FetchError('订阅请求超时。') from None
                    except (OSError, http.client.HTTPException):
                        raise FetchError('订阅下载失败，请检查本机网络和地址。') from None
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > self.max_bytes:
                        raise FetchError('订阅内容超过大小限制。')
                if length and len(data) != declared:
                    raise FetchError('订阅响应不完整。')
                usage = parse_subscription_userinfo(
                    response.getheader('Subscription-Userinfo'))
                etag = (response.getheader('ETag') or '')[:512]
                modified = (response.getheader('Last-Modified') or '')[:512]
                title = subscription_title(response.getheader('Profile-Title'),
                                           response.getheader('Content-Disposition'), visited)
                return FetchResult(bytes(data), usage, etag, modified, redirects, title)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
