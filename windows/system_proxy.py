"""Current-user default LAN system proxy (WinINet) and encrypted recovery records.

Only the current user's default LAN connection is handled. WinHTTP, other
users, VPN private connections, TUN, services, browsers and firewall are never
touched. Normal builds/tests use an injected adapter; the real WinINet adapter
is only invoked when the caller explicitly chooses system-proxy takeover.
"""
import copy
import ctypes as ct
import datetime
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PROXY_TYPE_DIRECT = 0x00000001
PROXY_TYPE_PROXY = 0x00000002
PROXY_TYPE_AUTO_PROXY_URL = 0x00000004
PROXY_TYPE_AUTO_DETECT = 0x00000008

FIELD_NAMES = ('proxy_enable', 'proxy_server', 'proxy_override',
               'auto_config_url', 'auto_detect')
BOOL_FIELDS = ('proxy_enable', 'auto_detect')
FIELD_DEFAULTS = {
    'proxy_enable': False, 'proxy_server': '', 'proxy_override': '',
    'auto_config_url': '', 'auto_detect': False,
}
REQUIRED_BYPASS = ('<local>', 'localhost', '127.0.0.1')
RECORD_VERSION = 1
MAX_BYPASS_LENGTH = 4096
MAX_URL_LENGTH = 2048
MAX_SERVER_LENGTH = 512


class SystemProxyError(Exception):
    """Sanitized system proxy error; never includes proxy values or credentials."""


class SystemProxyUnavailable(SystemProxyError):
    pass


class SystemProxyDenied(SystemProxyError):
    pass


class SystemProxyFailed(SystemProxyError):
    pass


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0).isoformat()


def _field(present=False, value=None):
    return {'present': bool(present), 'value': value}


def empty_snapshot():
    return {
        'available': True, 'supported': True, 'restricted': False,
        'reason': '', 'connection': '默认 LAN',
        'flags': _field(True, PROXY_TYPE_DIRECT),
        'fields': {name: _field(False, FIELD_DEFAULTS[name])
                   for name in FIELD_NAMES},
    }


def _clean_bool(value):
    return bool(value)


def _clean_str(value, limit):
    if (not isinstance(value, str) or len(value) > limit
            or any(char in value for char in ('\r', '\n', '\x00'))):
        raise SystemProxyFailed('代理字段无法无损保存，已停止操作。')
    return value


def normalize_snapshot(raw):
    result = empty_snapshot()
    if not isinstance(raw, dict):
        return result
    for key in ('available', 'supported', 'restricted'):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    if isinstance(raw.get('reason'), str):
        result['reason'] = raw['reason'][:200]
    if isinstance(raw.get('connection'), str):
        result['connection'] = raw['connection'][:80]
    flags = raw.get('flags')
    if isinstance(flags, dict):
        present = bool(flags.get('present'))
        value = flags.get('value', 0)
        if isinstance(value, int) and not isinstance(value, bool):
            result['flags'] = _field(present, value & 0x0f)
    fields = raw.get('fields')
    if isinstance(fields, dict):
        for name in FIELD_NAMES:
            item = fields.get(name)
            if not isinstance(item, dict):
                continue
            present = bool(item.get('present'))
            value = item.get('value')
            if name in BOOL_FIELDS:
                result['fields'][name] = _field(present, bool(value))
            else:
                limit = (MAX_SERVER_LENGTH if name == 'proxy_server' else
                         MAX_BYPASS_LENGTH if name == 'proxy_override' else
                         MAX_URL_LENGTH)
                clean = _clean_str(value, limit) if present else ''
                result['fields'][name] = _field(present, clean)
    return result


def classify(snapshot):
    snapshot = normalize_snapshot(snapshot)
    if snapshot.get('restricted'):
        return ['restricted']
    fields = snapshot['fields']
    flags = snapshot['flags']['value'] if snapshot['flags']['present'] else 0
    kinds = []
    manual = (bool(fields['proxy_enable']['value']) or
              bool(fields['proxy_server']['value']) or
              bool(flags & PROXY_TYPE_PROXY))
    pac = bool(fields['auto_config_url']['value']) or bool(
        flags & PROXY_TYPE_AUTO_PROXY_URL)
    auto = bool(fields['auto_detect']['value']) or bool(
        flags & PROXY_TYPE_AUTO_DETECT)
    if manual:
        kinds.append('manual')
    if pac:
        kinds.append('pac')
    if auto:
        kinds.append('autodetect')
    return kinds or ['none']


def describe(snapshot):
    kinds = classify(snapshot)
    if kinds == ['restricted']:
        return '组织/策略限制'
    names = {
        'none': '无代理', 'manual': '已有手动代理（可能含例外）',
        'pac': '已有 PAC 自动配置', 'autodetect': '已启用自动检测',
    }
    return '、'.join(names.get(kind, kind) for kind in kinds)


def safe_summary(snapshot):
    """Redacted snapshot summary; no raw proxy addresses, URLs or credentials."""
    snapshot = normalize_snapshot(snapshot)
    return {
        'available': snapshot['available'],
        'supported': snapshot['supported'],
        'restricted': snapshot['restricted'],
        'reason': snapshot['reason'],
        'kinds': classify(snapshot),
        'description': describe(snapshot),
        'flags': {'present': snapshot['flags']['present'],
                  'value': snapshot['flags']['value']},
        'fields': {name: {'present': snapshot['fields'][name]['present'],
                          'nonEmpty': bool(snapshot['fields'][name]['value'])}
                   for name in FIELD_NAMES},
    }


def bypass_list(original_snapshot):
    original = normalize_snapshot(original_snapshot)
    field = original['fields']['proxy_override']
    entries = []
    if field['present'] and field['value']:
        entries = [part.strip() for part in field['value'].split(';') if part.strip()]
    seen = {item.casefold() for item in entries}
    for required in REQUIRED_BYPASS:
        if required.casefold() not in seen:
            entries.append(required)
            seen.add(required.casefold())
    value = ';'.join(entries)
    if len(value) > MAX_BYPASS_LENGTH:
        raise ValueError('proxy bypass list too long')
    return value


def planned_snapshot(original_snapshot, port):
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError('invalid proxy port')
    original = normalize_snapshot(original_snapshot)
    planned = empty_snapshot()
    planned['connection'] = original.get('connection', '默认 LAN')
    planned['flags'] = _field(True, PROXY_TYPE_DIRECT | PROXY_TYPE_PROXY)
    planned['fields'] = {
        'proxy_enable': _field(True, True),
        'proxy_server': _field(True, '127.0.0.1:{}'.format(port)),
        'proxy_override': _field(True, bypass_list(original)),
        'auto_config_url': _field(True, ''),
        'auto_detect': _field(True, False),
    }
    return planned


def _field_value(snapshot, name):
    field = snapshot['fields'][name]
    return field['value'] if field['present'] else FIELD_DEFAULTS[name]


def same_exact(left, right):
    left = normalize_snapshot(left)
    right = normalize_snapshot(right)
    if (left['flags']['present'] != right['flags']['present']
            or left['flags']['value'] != right['flags']['value']):
        return False
    for name in FIELD_NAMES:
        a, b = left['fields'][name], right['fields'][name]
        if bool(a['present']) != bool(b['present']):
            return False
        if name in BOOL_FIELDS:
            if bool(a['value']) != bool(b['value']):
                return False
        elif (a['value'] if a['present'] else '') != (
                b['value'] if b['present'] else ''):
            return False
    return True


def matches_planned(planned, actual):
    planned = normalize_snapshot(planned)
    actual = normalize_snapshot(actual)
    if not actual.get('available', True) or actual.get('restricted'):
        return False
    for name in FIELD_NAMES:
        want = _field_value(planned, name)
        got = _field_value(actual, name)
        if name in BOOL_FIELDS:
            if bool(want) != bool(got):
                return False
        elif str(want) != str(got):
            return False
    want_flags = planned['flags']['value'] if planned['flags']['present'] else 0
    if actual['flags']['present']:
        if actual['flags']['value'] != want_flags:
            return False
    else:
        derived = PROXY_TYPE_DIRECT
        if _field_value(actual, 'proxy_enable') and _field_value(actual, 'proxy_server'):
            derived |= PROXY_TYPE_PROXY
        if _field_value(actual, 'auto_config_url'):
            derived |= PROXY_TYPE_AUTO_PROXY_URL
        if _field_value(actual, 'auto_detect'):
            derived |= PROXY_TYPE_AUTO_DETECT
        if derived != want_flags:
            return False
    return True


def checked_snapshot(raw):
    """Never substitute default values for incomplete capture or recovery data."""
    if not isinstance(raw, dict) or raw.get('connection') != '默认 LAN':
        raise SystemProxyFailed('无法确认默认 LAN 配置。')
    for key in ('supported', 'available', 'restricted'):
        if type(raw.get(key)) is not bool:
            raise SystemProxyFailed('系统代理状态不完整。')
    for key in ('flags',) + FIELD_NAMES:
        field = raw.get('flags') if key == 'flags' else (raw.get('fields') or {}).get(key)
        if not isinstance(field, dict) or type(field.get('present')) is not bool:
            raise SystemProxyFailed('系统代理字段不完整。')
        value = field.get('value')
        if key == 'flags':
            if not field['present'] or type(value) is not int or not 0 <= value <= 15:
                raise SystemProxyFailed('无法无损保存系统代理标志。')
        elif type(value) is not (bool if key in BOOL_FIELDS else str):
            raise SystemProxyFailed('不支持的系统代理字段类型。')
    return normalize_snapshot(raw)


def owned_partial(record, current):
    """An interrupted write can contain old and planned fields, never third values."""
    original, planned = record['original'], record['planned']
    server = current['fields']['proxy_server']
    return (record.get('phase') in ('applying', 'restoring', 'failed')
            and server == planned['fields']['proxy_server']
            and current['flags']['value'] in (PROXY_TYPE_DIRECT, original['flags']['value'],
                                               planned['flags']['value'])
            and all(current['fields'][key] in (original['fields'][key], planned['fields'][key])
                    for key in FIELD_NAMES))


class UnavailableSystemProxy:
    def __init__(self, reason='当前系统不支持 Windows 当前用户默认 LAN 系统代理。'):
        self.reason = reason

    def available_hint(self):
        return False

    def query(self):
        snapshot = empty_snapshot()
        snapshot.update({'available': False, 'supported': False,
                         'reason': self.reason})
        return snapshot

    def write(self, snapshot):
        raise SystemProxyUnavailable(self.reason)

    def notify(self):
        raise SystemProxyUnavailable(self.reason)


if os.name == 'nt':
    from ctypes import wintypes

    class _FileTime(ct.Structure):
        _fields_ = [('dwLowDateTime', wintypes.DWORD),
                    ('dwHighDateTime', wintypes.DWORD)]

    class _OptValue(ct.Union):
        _fields_ = [('dwValue', wintypes.DWORD),
                    ('pszValue', wintypes.LPCWSTR),
                    ('ftValue', _FileTime)]

    class _PerConnOption(ct.Structure):
        _fields_ = [('dwOption', wintypes.DWORD), ('value', _OptValue)]

    class _PerConnOptionList(ct.Structure):
        _fields_ = [('dwSize', wintypes.DWORD),
                    ('pszConnection', wintypes.LPCWSTR),
                    ('dwOptionCount', wintypes.DWORD),
                    ('dwOptionError', wintypes.DWORD),
                    ('pOptions', ct.POINTER(_PerConnOption))]

    _OPT_FLAGS = 1
    _OPT_FLAGS_UI = 10
    _OPT_PROXY_SERVER = 2
    _OPT_PROXY_BYPASS = 3
    _OPT_AUTOCONFIG_URL = 4
    _INTERNET_OPTION_PER_CONNECTION_OPTION = 75
    _INTERNET_OPTION_SETTINGS_CHANGED = 39
    _INTERNET_OPTION_REFRESH = 37
    _REG_PATH = r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
    _POLICY_USER = r'Software\Policies\Microsoft\Windows\CurrentVersion\Internet Settings'
    _POLICY_MACHINE = r'SOFTWARE\Policies\Microsoft\Windows\CurrentVersion\Internet Settings'
    _POLICY_MACHINE_IE = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Internet Settings'


class WinInetSystemProxy:
    """Current-user default LAN WinINet per-connection options adapter."""

    def __init__(self):
        if os.name != 'nt':
            raise SystemProxyUnavailable('仅支持 Windows 当前用户默认 LAN。')
        import winreg
        self.winreg = winreg
        self.wininet = ct.WinDLL('wininet', use_last_error=True)
        self.wininet.InternetQueryOptionW.argtypes = [
            ct.c_void_p, wintypes.DWORD, ct.c_void_p, ct.POINTER(wintypes.DWORD)]
        self.wininet.InternetQueryOptionW.restype = wintypes.BOOL
        self.wininet.InternetSetOptionW.argtypes = [
            ct.c_void_p, wintypes.DWORD, ct.c_void_p, wintypes.DWORD]
        self.wininet.InternetSetOptionW.restype = wintypes.BOOL

    def available_hint(self):
        return True

    def _policy_restriction(self):
        winreg = self.winreg
        relevant = {'proxyenable', 'proxyserver', 'proxyoverride',
                    'autoconfigurl', 'autodetect', 'proxysettingsperuser'}
        panel = r'Software\Policies\Microsoft\Internet Explorer\Control Panel'
        for root, path in ((winreg.HKEY_CURRENT_USER, _POLICY_USER),
                           (winreg.HKEY_LOCAL_MACHINE, _POLICY_MACHINE),
                           (winreg.HKEY_CURRENT_USER, panel),
                           (winreg.HKEY_LOCAL_MACHINE, panel)):
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
                    index = 0
                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(key, index)
                        except OSError as exc:
                            if exc.winerror == 259:
                                break
                            raise
                        index += 1
                        if (name.casefold() in relevant or
                                (path == panel and name.casefold() in ('proxy', 'autoconfig') and value)):
                            return '检测到组织代理策略设置，未修改系统代理。'
            except FileNotFoundError:
                pass
            except OSError:
                return '无法确认组织策略，未修改系统代理。'
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _POLICY_MACHINE_IE,
                                0, winreg.KEY_READ) as key:
                value, kind = winreg.QueryValueEx(key, 'ProxySettingsPerUser')
                if kind == winreg.REG_DWORD and int(value) == 0:
                    return '系统策略要求按计算机统一设置代理，未修改当前用户代理。'
        except FileNotFoundError:
            pass
        except OSError:
            return '无法确认计算机策略，未修改系统代理。'
        return ''

    def _read_registry(self):
        winreg = self.winreg
        fields = {name: _field(False, FIELD_DEFAULTS[name])
                  for name in FIELD_NAMES}
        mapping = (
            ('proxy_enable', 'ProxyEnable', 'bool'),
            ('proxy_server', 'ProxyServer', 'str'),
            ('proxy_override', 'ProxyOverride', 'str'),
            ('auto_config_url', 'AutoConfigURL', 'str'),
            ('auto_detect', 'AutoDetect', 'bool'),
        )
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0,
                                winreg.KEY_READ) as key:
                for field, reg_name, kind in mapping:
                    try:
                        value, value_type = winreg.QueryValueEx(key, reg_name)
                    except FileNotFoundError:
                        continue
                    if kind == 'bool':
                        if value_type != winreg.REG_DWORD or value not in (0, 1):
                            raise SystemProxyFailed('代理开关格式不支持无损恢复。')
                        fields[field] = _field(True, bool(value))
                    else:
                        if value_type != winreg.REG_SZ or not isinstance(value, str):
                            raise SystemProxyFailed('代理字段格式不支持无损恢复。')
                        limit = (MAX_SERVER_LENGTH if field == 'proxy_server'
                                 else MAX_BYPASS_LENGTH if field == 'proxy_override'
                                 else MAX_URL_LENGTH)
                        fields[field] = _field(True, _clean_str(value, limit))
        except PermissionError:
            raise SystemProxyDenied('没有权限读取当前用户系统代理设置。') from None
        except OSError:
            raise SystemProxyFailed('无法读取当前用户默认 LAN 代理设置。') from None
        return fields

    def _query_flags(self, option_id):
        try:
            option = _PerConnOption()
            option.dwOption = option_id
            options = (_PerConnOption * 1)(option)
            listing = _PerConnOptionList()
            listing.dwSize = ct.sizeof(_PerConnOptionList)
            listing.pszConnection = None
            listing.dwOptionCount = 1
            listing.dwOptionError = 0
            listing.pOptions = ct.cast(options, ct.POINTER(_PerConnOption))
            size = wintypes.DWORD(ct.sizeof(_PerConnOptionList))
            ok = self.wininet.InternetQueryOptionW(
                None, _INTERNET_OPTION_PER_CONNECTION_OPTION,
                ct.byref(listing), ct.byref(size))
            if ok:
                return int(options[0].value.dwValue)
        except Exception:
            pass
        return None

    def query(self):
        fields = self._read_registry()
        restricted = self._policy_restriction()
        flags = self._query_flags(_OPT_FLAGS_UI)
        if flags is None:
            flags = self._query_flags(_OPT_FLAGS)
        if flags == 0:
            raise SystemProxyFailed('Windows 返回的默认 LAN 代理标志为 0，无法确认设置，已停止写入。')
        if flags is None or flags & ~0x0f:
            raise SystemProxyFailed('无法读取完整的 WinINet 代理标志。')
        snapshot = empty_snapshot()
        snapshot['flags'] = _field(True, flags)
        snapshot['fields'] = fields
        snapshot['restricted'] = bool(restricted)
        snapshot['reason'] = restricted
        return snapshot

    def _sync_registry(self, snapshot):
        winreg = self.winreg
        mapping = (
            ('proxy_enable', 'ProxyEnable'),
            ('proxy_server', 'ProxyServer'),
            ('proxy_override', 'ProxyOverride'),
            ('auto_config_url', 'AutoConfigURL'),
            ('auto_detect', 'AutoDetect'),
        )
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _REG_PATH, 0,
                                    winreg.KEY_SET_VALUE) as key:
                for field, reg_name in mapping:
                    item = snapshot['fields'][field]
                    if not item['present']:
                        try:
                            winreg.DeleteValue(key, reg_name)
                        except FileNotFoundError:
                            pass
                        continue
                    if field in BOOL_FIELDS:
                        winreg.SetValueEx(key, reg_name, 0, winreg.REG_DWORD,
                                          1 if item['value'] else 0)
                    else:
                        winreg.SetValueEx(key, reg_name, 0, winreg.REG_SZ,
                                          str(item['value']))
        except PermissionError:
            raise SystemProxyDenied('没有权限修改当前用户系统代理设置。') from None
        except OSError:
            raise SystemProxyFailed('无法写入当前用户系统代理设置。') from None

    def write(self, snapshot):
        restricted = self._policy_restriction()
        if restricted:
            raise SystemProxyDenied(restricted)
        snapshot = checked_snapshot(snapshot)
        flags = snapshot['flags']['value']
        server = (_field_value(snapshot, 'proxy_server')
                  if snapshot['fields']['proxy_server']['present'] else None)
        bypass = (_field_value(snapshot, 'proxy_override')
                  if snapshot['fields']['proxy_override']['present'] else None)
        autoconfig = (_field_value(snapshot, 'auto_config_url')
                      if snapshot['fields']['auto_config_url']['present'] else None)
        server = server or None
        bypass = bypass or None
        autoconfig = autoconfig or None
        try:
            psz_server = ct.c_wchar_p(server) if server is not None else ct.c_wchar_p()
            psz_bypass = ct.c_wchar_p(bypass) if bypass is not None else ct.c_wchar_p()
            psz_autoconfig = (ct.c_wchar_p(autoconfig)
                              if autoconfig is not None else ct.c_wchar_p())
            options = (_PerConnOption * 4)()
            options[0].dwOption = _OPT_FLAGS
            options[0].value.dwValue = flags
            options[1].dwOption = _OPT_PROXY_SERVER
            options[1].value.pszValue = psz_server
            options[2].dwOption = _OPT_PROXY_BYPASS
            options[2].value.pszValue = psz_bypass
            options[3].dwOption = _OPT_AUTOCONFIG_URL
            options[3].value.pszValue = psz_autoconfig
            listing = _PerConnOptionList()
            listing.dwSize = ct.sizeof(_PerConnOptionList)
            listing.pszConnection = None
            listing.dwOptionCount = 4
            listing.dwOptionError = 0
            listing.pOptions = ct.cast(options, ct.POINTER(_PerConnOption))
            ok = self.wininet.InternetSetOptionW(
                None, _INTERNET_OPTION_PER_CONNECTION_OPTION,
                ct.byref(listing), ct.sizeof(_PerConnOptionList))
            if not ok:
                error = ct.get_last_error()
                if error in (5, 87):
                    raise SystemProxyDenied('权限不足或策略禁止修改系统代理。')
                raise SystemProxyFailed('无法设置当前用户默认 LAN 系统代理。')
        except SystemProxyError:
            raise
        except Exception:
            raise SystemProxyFailed('无法调用 WinINet 系统代理接口。') from None
        self._sync_registry(snapshot)

    def notify(self):
        try:
            if not self.wininet.InternetSetOptionW(
                    None, _INTERNET_OPTION_SETTINGS_CHANGED, None, 0):
                raise SystemProxyFailed('无法通知 Windows 系统代理设置已更改。')
            if not self.wininet.InternetSetOptionW(
                    None, _INTERNET_OPTION_REFRESH, None, 0):
                raise SystemProxyFailed('Windows 代理刷新失败。')
        except SystemProxyError:
            raise
        except Exception:
            raise SystemProxyFailed('无法通知 Windows 系统代理设置已更改。') from None


def default_adapter():
    if os.name == 'nt':
        try:
            return WinInetSystemProxy()
        except Exception:
            return UnavailableSystemProxy('无法初始化 Windows 当前用户默认 LAN 系统代理。')
    return UnavailableSystemProxy('当前系统不支持 Windows 当前用户默认 LAN 系统代理。')


class SystemProxyController:
    """Adapter wrapper plus DPAPI-protected recovery record storage."""

    def __init__(self, adapter, protector, data_root):
        self.adapter = adapter
        self.protector = protector
        self.path = Path(data_root) / 'system_proxy.bin'

    def query(self):
        try:
            return checked_snapshot(self.adapter.query())
        except SystemProxyError:
            raise
        except PermissionError:
            raise SystemProxyDenied('没有权限读取当前用户系统代理设置。') from None
        except Exception:
            raise SystemProxyFailed('无法读取当前用户默认 LAN 系统代理设置。') from None

    def write(self, snapshot, *, expected):
        try:
            current = self.query()
            if current['restricted'] or not current['available'] or not current['supported']:
                raise SystemProxyDenied('当前策略或权限不允许写入系统代理。')
            if not same_exact(current, expected):
                raise SystemProxyFailed('写入前系统代理值已改变，未覆盖。')
            self.adapter.write(checked_snapshot(snapshot))
        except SystemProxyError:
            raise
        except PermissionError:
            raise SystemProxyDenied('没有权限修改当前用户系统代理设置。') from None
        except Exception:
            raise SystemProxyFailed('无法写入当前用户默认 LAN 系统代理设置。') from None

    def notify(self):
        try:
            self.adapter.notify()
        except SystemProxyError:
            raise
        except Exception:
            raise SystemProxyFailed('无法通知 Windows 系统代理设置已更改。') from None

    def load_record(self):
        if not self.path.is_file():
            return None
        try:
            raw = self.protector(self.path.read_bytes(), True)
            record = json.loads(raw.decode('utf-8'))
            if not isinstance(record, dict) or record.get('version') != RECORD_VERSION:
                raise ValueError()
            for key in ('original', 'planned'):
                if not isinstance(record.get(key), dict):
                    raise ValueError()
                record[key] = checked_snapshot(record[key])
            if (record.get('adapter') != 'wininet-default-lan'
                    or not record.get('instance_id') or not record.get('pid')
                    or record.get('phase') not in ('applying', 'active', 'restoring', 'failed',
                                                   'repair_required', 'restored', 'external_preserved')
                    or not same_exact(planned_snapshot(record['original'], record['port']), record['planned'])):
                raise ValueError()
            if isinstance(record.get('actual'), dict):
                record['actual'] = checked_snapshot(record['actual'])
            else:
                record['actual'] = None
            return record
        except Exception:
            raise SystemProxyFailed('系统代理恢复记录损坏或属于其他账户，未修改系统代理。') from None

    def save_record(self, record):
        record = copy.deepcopy(record)
        record['version'] = RECORD_VERSION
        record['updated_at'] = now_iso()
        raw = json.dumps(record, ensure_ascii=False, sort_keys=True).encode('utf-8')
        temporary = None
        try:
            protected = self.protector(raw, False)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=str(self.path.parent), delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(protected)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(str(temporary), str(self.path))
            temporary = None
        except Exception:
            raise SystemProxyFailed('无法保存加密的系统代理恢复记录。') from None
        finally:
            if temporary is not None:
                try:
                    temporary.unlink()
                except OSError:
                    pass

    def clear_record(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            raise SystemProxyFailed('无法清除系统代理恢复记录。') from None
