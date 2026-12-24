"""T07 portable Windows runner. Physical or networked machines use memory settings."""
import copy
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import winreg
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import system_proxy_real_windows as probe
from system_proxy_real_windows import standalone, system_proxy as sp

CASES = [('none', '无代理', 10), ('manual', '手动代理和例外', 1),
         ('pac', 'PAC 脚本', 1), ('auto', '自动检测', 1),
         ('external', '外部修改', 1)]
SYS = Path(os.environ['SystemRoot']) / 'System32'


def snapshot(kind):
    value = sp.empty_snapshot()
    value['flags']['value'] = dict(none=1, manual=3, pac=5, auto=9, external=3)[kind]
    fields = dict(proxy_enable=kind in ('manual', 'external'),
                  proxy_server={'manual': '127.0.0.1:30001',
                                'external': '127.0.0.1:30003'}.get(kind, ''),
                  proxy_override='*.example.invalid;<local>' if kind == 'manual' else '',
                  auto_config_url='http://127.0.0.1:30002/test.pac' if kind == 'pac' else '',
                  auto_detect=kind == 'auto')
    for name, data in fields.items():
        value['fields'][name] = {'present': True, 'value': data}
    return sp.checked_snapshot(value)


class MemoryLAN:
    def __init__(self):
        self.value = snapshot('none')

    def available_hint(self):
        return True

    def query(self):
        return copy.deepcopy(self.value)

    def write(self, value):
        self.value = copy.deepcopy(value)

    def notify(self):
        pass


def guest_offline():
    """Require recognized virtual hardware and zero active non-loopback interfaces."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\BIOS') as key:
            product = winreg.QueryValueEx(key, 'SystemProductName')[0].strip().lower()
            maker = winreg.QueryValueEx(key, 'SystemManufacturer')[0].strip().lower()
        if not ((maker == 'microsoft corporation' and product == 'virtual machine') or
                (maker == 'vmware, inc.' and product.startswith('vmware')) or
                (maker in ('innotek gmbh', 'oracle corporation') and product == 'virtualbox') or
                (maker == 'qemu' and product.startswith('standard pc'))):
            return False
        command = ("$ErrorActionPreference='Stop'; "
                   "$up=@([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | "
                   "Where-Object { $_.OperationalStatus -eq 'Up' -and $_.NetworkInterfaceType -ne 'Loopback' }); "
                   "if ($up.Count -eq 0) { 'OFFLINE' }")
        return run_local(['WindowsPowerShell/v1.0/powershell.exe', '-NoProfile',
                          '-NonInteractive', '-Command', command]).strip() == b'OFFLINE'
    except Exception:
        return False


def run_local(argv):
    return subprocess.check_output([str(SYS / argv[0])] + argv[1:], timeout=15,
                                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def scope():
    """Keep raw snapshots in memory only. No network requests."""
    def digest(data):
        return hashlib.sha256(data).hexdigest()
    values = {}
    for key, command in (
        ('winhttp', ['netsh.exe', 'winhttp', 'show', 'proxy']),
        ('interfaces', ['WindowsPowerShell/v1.0/powershell.exe', '-NoProfile', '-NonInteractive',
                        '-Command', "$ErrorActionPreference='Stop'; "
                        "[Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | "
                        "Sort-Object Id | ForEach-Object { $_.Id + ':' + $_.OperationalStatus }"])):
        try:
            values[key] = digest(run_local(command))
        except Exception:
            values[key] = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r'Software\Microsoft\Windows\CurrentVersion\Internet Settings\Connections') as key:
            items = [winreg.EnumValue(key, i) for i in range(winreg.QueryInfoKey(key)[1])]
            others = sorted(x for x in items if x[0].lower() not in
                            ('defaultconnectionsettings', 'savedlegacysettings', 'winhttpsettings'))
            values['non_default_connections'] = digest(repr(others).encode())
    except FileNotFoundError:
        values['non_default_connections'] = digest(b'[]')
    except OSError:
        values['non_default_connections'] = None
    return values


class AuditedLAN(sp.WinInetSystemProxy):
    """Record only flag bits, field shape and failing operation in the isolated VM."""
    def __init__(self, report):
        super().__init__()
        self.events = report.setdefault('native', [])

    def mark(self, step, value):
        flags = value['flags']['value']
        shape = {key: (None if not x['present'] else bool(x['value']))
                 for key, x in value['fields'].items()}
        event = dict(step=step, flags=flags, fields=shape)
        if step == 'read':
            event['ui'] = self._query_flags(sp._OPT_FLAGS_UI)
            event['effective'] = self._query_flags(sp._OPT_FLAGS)
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sp._REG_PATH + r'\Connections') as key:
                    raw, _ = winreg.QueryValueEx(key, 'DefaultConnectionSettings')
                    if isinstance(raw, bytes) and len(raw) >= 12:
                        event['default_flags'] = int.from_bytes(raw[8:12], 'little')
            except OSError:
                pass
        if not self.events or self.events[-1] != event:
            self.events.append(event)

    def query(self):
        try:
            value = super().query()
        except sp.SystemProxyFailed:
            unavailable = sp.empty_snapshot()
            unavailable['flags']['value'] = None
            unavailable['fields'] = self._read_registry()
            self.mark('read', unavailable)
            raise
        self.mark('read', value)
        return value

    def write(self, value):
        self.mark('write', value)
        super().write(value)
        self.events.append({'step': 'written'})

    def notify(self):
        super().notify()
        self.events.append({'step': 'notified'})


def write_checked(adapter, expected, target, real):
    if real and not guest_offline():
        raise RuntimeError('隔离条件改变，停止写入，请还原虚拟机快照。')
    current = sp.checked_snapshot(adapter.query())
    if (current['restricted'] or not current['available'] or not current['supported']
            or not sp.same_exact(current, expected)):
        raise RuntimeError('设置变化或权限不足，已停止，未覆盖外部值。')
    if sp.same_exact(current, target):
        return
    adapter.write(target)
    adapter.notify()
    if not sp.same_exact(adapter.query(), target):
        raise RuntimeError('测试初态或清理值回读不符，请还原隔离机快照。')


def direct_client(path, port):
    with socket.create_connection(('127.0.0.1', port), timeout=6) as sock:
        sock.sendall(b'GET http://rh-check.invalid' + path +
                     b' HTTP/1.1\r\nHost: rh-check.invalid\r\nConnection: close\r\n\r\n')
        with sock.makefile('rb') as response:
            return response.read(4096).endswith(b'via=A')


def execute(adapter, work, report, real, save):
    original = sp.checked_snapshot(adapter.query())
    if original['restricted'] or not original['supported'] or not original['available']:
        raise RuntimeError('当前策略不允许此项测试。')
    expected = original
    report['baseline'] = sp.safe_summary(original)
    report['restored'] = False
    try:
        for kind, title, count in CASES:
            print('  {} × {} …'.format(title, count), end='', flush=True)
            case = {'case': kind, 'cycles': [], 'passed': False}
            report['cases'].append(case)
            initial = snapshot('none' if kind == 'external' else kind)
            write_checked(adapter, expected, initial, real)
            expected = initial
            directory = work / kind
            directory.mkdir()
            session = standalone.StandaloneSession(standalone.default_core_path(),
                      data_root=directory, system_proxy_adapter=adapter)
            args = SimpleNamespace(rounds=count, port=0, hold_seconds=0,
                                   expect_external=(kind == 'external'))

            def client(path, port):
                nonlocal expected
                record = session.proxy_ctl.load_record()
                if (not record or not sp.same_exact(record['original'], initial)
                        or not sp.same_exact(record['planned'], adapter.query())
                        or record['planned']['fields']['proxy_server']['value'] != '127.0.0.1:%d' % port):
                    raise RuntimeError('接管记录与实际端口不符。')
                passed = (probe.follow_system if real else direct_client)(path, port)
                if passed and args.expect_external:
                    target = snapshot('external')
                    write_checked(adapter, record['planned'], target, real)
                    expected = target
                return passed

            try:
                probe.exercise(session, directory, args, case, client)
            finally:
                session.close()
            if (len(case['cycles']) != count or not sp.same_exact(adapter.query(), expected)
                    or any(not (c['via_A'] and c['disconnected'] and
                                c['external_preserved' if args.expect_external else 'restored_exact'])
                           for c in case['cycles'])):
                raise RuntimeError('断开后的最终状态与预期不符。')
            case['passed'] = True
            save()
            print('  通过', flush=True)
    finally:
        # External case preservation is verified above, before fixture cleanup.
        # Only a known fixture value may be reverted. Never overwrite a third value.
        if sp.same_exact(adapter.query(), expected):
            write_checked(adapter, expected, original, real)
        report['restored'] = sp.same_exact(adapter.query(), original)
        if not report['restored'] and sys.exc_info()[0] is None:
            raise RuntimeError('测试前状态未确认恢复，停止后续操作，请回滚隔离机快照。')


def main():
    if sys.argv[1:] not in ([], ['--safe'], ['--sandbox']):
        return 2
    sandbox = sys.argv[1:] == ['--sandbox']
    if os.name != 'nt' or not (ROOT / 'windows/mihomo').is_dir():
        print('请使用解压后的 T07 一键测试包。')
        return 2
    os.environ.pop(probe.ENV_GUARD, None)
    real = False
    if sys.argv[1:] != ['--safe'] and guest_offline():
        answer = ct.windll.user32.MessageBoxW(None,
            '是否确认这是断网 Windows 沙盒，或已留快照的断网测试虚拟机？\n\n'
            '选择“是”会临时写入本账户默认 LAN 代理并自动恢复。\n'
            '选择“否”不写系统代理。日用账户请选择“否”。',
            'RelayHarbor T07 · 确认隔离环境', 0x134)
        real = answer == 6 and guest_offline()
    if sandbox and not real:
        print('未确认可用的断网沙盒，已停止。未写入代理设置。')
        return 2
    if real:
        os.environ[probe.ENV_GUARD] = probe.ENV_VALUE
        print('模式：断网隔离机 · 真实 WinINet 接管')
    else:
        print('模式：安全自测 · 真实 Mihomo + 内存代理设置，不写系统代理。')
        print('真实接管尚待隔离机验证。')
    output = Path(r'C:\RH-T07-Reports') if sandbox else ROOT / 'results'
    if sandbox and not output.is_dir():
        print('沙盒结果目录未映射，已停止。')
        return 2
    output.mkdir(exist_ok=True)
    dest = output / ('T07-' + ('WinINet-' if real else 'Safe-') +
                     datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
    report = {'mode': 'isolated-wininet' if real else 'safe-simulated',
              'real_wininet_tested': False, 'cases': [], 'passed': False,
              'other_accounts': 'not independently verified'}

    def save():
        tmp = dest.with_suffix('.part')
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(dest)

    try:
        core = standalone.default_core_path()
        if hashlib.sha256(core.read_bytes()).hexdigest() != standalone.CORE_SHA256:
            raise RuntimeError('内核校验失败，未启动。')
        adapter = AuditedLAN(report) if real else MemoryLAN()
        before = scope()
        save()
        try:
            with tempfile.TemporaryDirectory(prefix='RH-T07-') as tmp:
                execute(adapter, Path(tmp), report, real, save)
        finally:
            after = scope()
            report['unchanged'] = {key: (None if None in (value, after[key]) else value == after[key])
                                   for key, value in before.items()}
        if any(value is not True for value in report['unchanged'].values()):
            raise RuntimeError('系统环境对比有差异或不可用，请检查报告。')
        report['passed'] = True
        report['real_wininet_tested'] = real
        print('\n' + ('真实接管测试通过' if real else '安全自测通过（未验证真实接管）') + '，5 组共 14 轮。')
    except Exception as exc:
        report['failure'] = type(exc).__name__
        import traceback
        report['source'] = [f'{Path(frame.filename).name}:{frame.lineno}'
                            for frame in traceback.extract_tb(exc.__traceback__)]
        if isinstance(exc, sp.SystemProxyError):
            report['proxy_error'] = str(exc)
        if (real and not report['cases'] and report.get('native')
                and all(event['step'] == 'read' for event in report['native'])
                and report['native'][-1].get('ui') == 0):
            report['blocked_before_write'] = True
        report['step'] = report['cases'][-1]['case'] if report['cases'] else 'preflight'
        print('\n未通过，阶段：{}，错误：{}。'.format(report['step'], type(exc).__name__))
        if type(exc) is RuntimeError and str(exc) in PUBLIC_ERRORS:
            print(str(exc))
            report['detail'] = str(exc)
        if report.get('blocked_before_write'):
            print('当前环境无法核实 WinINet 标志，预检已停止，未写入代理。请改用独立断网虚拟机。')
        elif real:
            print('请保留报告后还原隔离机快照。')
    finally:
        save()
        print('结果文件：', dest)
    if sandbox:
        if report['passed']:
            result = '5 组 14 轮测试通过，代理已恢复。'
        elif report.get('blocked_before_write'):
            result = '当前沙盒返回的 WinINet 标志为 0。已在预检停止，未写入代理。请改用独立断网 Windows 虚拟机。'
        else:
            result = '未通过。请检查脱敏报告并关闭本次沙盒。'
        ct.windll.user32.MessageBoxW(None, result + '\n\n宿主机报告目录：build\\T07-Sandbox-Reports\n' +
                                    dest.name, 'RelayHarbor T07 · 测试结果',
                                    0x40 if report['passed'] else 0x30)
    return 0 if report['passed'] else 1


PUBLIC_ERRORS = {
    'Local fixture import failed.', 'Takeover not confirmed.',
    'Local front did not receive the system client probe.',
    'Stopped: external change or restoration not confirmed.',
    'External value preservation not verified.',
    '系统环境对比有差异或不可用，请检查报告。',
    '内核校验失败，未启动。', '当前策略不允许此项测试。',
    '接管记录与实际端口不符。', '设置变化或权限不足，已停止，未覆盖外部值。',
    '测试初态或清理值回读不符，请还原隔离机快照。',
    '测试前状态未确认恢复，停止后续操作，请回滚隔离机快照。',
    '隔离条件改变，停止写入，请还原虚拟机快照。',
    '断开后的最终状态与预期不符。'
}

if __name__ == '__main__':
    raise SystemExit(main())
