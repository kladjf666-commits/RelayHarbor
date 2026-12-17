"""One serialized, local-only Windows command. JSON stdin/stdout, no secrets in argv."""
import ctypes as ct
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
if not (HERE/'control.py').exists() and HERE.name == 'windows':
    sys.path.insert(0, str(HERE.parent/'shared'))
import control
import routing
import firefox_binding as firefox


class Problem(Exception):
    pass


class Blob(ct.Structure):
    _fields_ = [('size', ct.c_uint32), ('data', ct.c_void_p)]


def protect(data, decrypt=False):
    buf = ct.create_string_buffer(data)
    src, dst = Blob(len(data), ct.addressof(buf)), Blob()
    api = ct.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise Problem('无法访问当前 Windows 账户的加密配置。')
    try:
        return ct.string_at(dst.data, dst.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))


def endpoint(p):
    host = p['server'].strip()
    kind = p['type']
    try:
        port = int(p['port'])
        if not 1 <= port <= 65535:
            raise ValueError()
    except (ValueError, TypeError):
        raise Problem('端口应为 1 到 65535 之间的整数。')
    if kind not in ('http', 'https', 'socks5') or not host:
        raise Problem('请填写服务器并选择协议。')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if len(host)>253 or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', s)
                                    for s in host.split('.')):
            raise Problem('服务器只填写域名或 IP，不含协议、路径和端口。')
    if bool(p.get('username')) != bool(p.get('password')):
        raise Problem('用户名和密码需同时填写或同时留空。')
    return dict(server=host, port=port, type='socks5' if kind=='socks5' else 'http',
                tls=kind=='https', username=p.get('username',''), password=p.get('password',''), udp=False)


def save_atomic(file, data):
    with NamedTemporaryFile(dir=file.parent, delete=False) as handle:
        name = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            name.replace(file)
        finally:
            name.unlink(missing_ok=True)


def fingerprint(data):
    return hashlib.sha256(data.encode('utf8')).hexdigest()


def rule_signature(items):
    # Ignore live counters. A matching mode tag alone cannot certify loaded rules.
    return fingerprint(json.dumps([(r['type'],r.get('payload'),r['proxy']) for r in items]))


class Engine:
    def __init__(self, folder, api, config):
        self.file = folder/'state.bin'
        self.pending = folder/'applying'
        self.api, self.config = api, config
        self.live = None
        self.error = ''
        self.ready = False
        self.state = dict(version=1, rev=0, profile=None, apps=[], mode='rule', enabled=False, source='')
        if self.file.exists():
            try:
                self.state = json.loads(protect(self.file.read_bytes(), True))
                if self.state['version'] != 1 or self.state['mode'] not in ('rule','global'):
                    raise ValueError()
                apps=self.state['apps']
                if any(app['policy'] not in ('original','residential') for app in apps):
                    raise ValueError()
                if sum(a.get('adapter')=='firefox' for a in apps) != int(bool(self.state.get('firefox'))):
                    raise ValueError()
            except Exception:
                raise Problem('本地配置损坏或属于其他账户，已停止写入。')

    def inspect(self):
        try:
            self.settings = self.api('/configs')
            self.db = self.api('/proxies')['proxies']
            if (control.OLD.intersection(self.db) or
                any(n.startswith(('__relayharbor_exit_', control.PREVIOUS)) for n in self.db)):
                raise Problem('旧版助手正在控制路由，请先在旧版关闭两个开关。')
            self.live = control.active(self.db)
            if self.settings['mode'].lower() != 'rule':
                raise Problem('请在 Clash Verge 中选择规则模式。')
            if not self.config.is_file():
                raise Problem('未找到 Verge 的运行配置。')
            self.ready = True
        except Problem as exc:
            self.error = str(exc)
        except Exception:
            self.error = '未连接到 Clash Verge，请检查本地控制接口。'

    def snapshot(self):
        s = self.state
        p = dict(s['profile'] or {})
        p['hasPassword'] = bool(p.pop('password', ''))
        live = self.live[0] if self.live else 'off'
        wanted = s['mode'] if s['enabled'] else 'off'
        synced = self.ready and live == wanted and not self.pending.exists()
        if synced and (s['enabled'] or self.process_guard(s)):
            synced = (s['source'] == fingerprint(self.config.read_text(encoding='utf-8-sig'))
                      and s.get('rules') == rule_signature(self.api('/rules')['rules']))
        info = self.error
        if not synced and not info:
            info = '运行配置已变化，请重新应用或关闭住宅。'
        return dict(rev=s['rev'], enabled=s['enabled'], pending=self.pending.exists(),
                    mode=s['mode'], ready=self.ready,
                    active=live, synced=synced, message=info, profile=p, apps=s['apps'],
                    tun=bool(((getattr(self,'settings',None) or {}).get('tun') or {}).get('enable')))

    @staticmethod
    def process_guard(s):
        return any(a.get('adapter')=='process' for a in s['apps'])

    def apply(self, s, networks):
        if not self.ready:
            raise Problem(self.error)
        text = self.config.read_text(encoding='utf-8-sig')
        mode = s['mode'] if s['enabled'] else 'off'
        base = control.native(text, self.settings)
        if s['enabled'] and not s['profile']:
            raise Problem('请先保存住宅代理。')
        node = endpoint(s['profile']) if s['enabled'] else None
        entry = control.new_listener() if s['enabled'] and (s.get('firefox') or self.process_guard(s)) else None
        s['entry'] = entry
        try:
            payload = routing.compile_policy(base, self.db, node, mode, s['apps'], networks, entry)
        except control.StaleSubscription:
            raise Problem('订阅正在切换，请稍后重试。')
        except ValueError:
            raise Problem('当前订阅或应用路径不支持安全改写，未应用。')
        if text != self.config.read_text(encoding='utf-8-sig'):
            raise Problem('订阅已更换，请刷新后重试。')
        save_atomic(self.pending, str(s['rev']).encode('ascii'))
        self.api('/configs?force=false', payload)
        after = self.api('/proxies')['proxies']
        live = control.active(after)
        groups = lambda db: {n:p['all'] for n,p in db.items() if 'all' in p}
        ok = (live[0] if live else 'off') == mode
        if s['enabled']:
            before, now = groups(self.db), groups(after)
            ok &= before.keys() == now.keys()
            if not control.block(text,'proxy-providers'):
                ok &= before == now
        if s['enabled'] or self.process_guard(s):
            rules = self.api('/rules')['rules']
            s['rules'] = rule_signature(rules)
            expected=[]
            for app in s['apps']:
                if app['policy']=='original' and s['enabled']:
                    expected.extend([routing.ORIGINAL, 'REJECT'])
                elif app.get('adapter')=='process':
                    if s['enabled']:
                        expected.append(entry['proxy'])
                    expected.append('REJECT')
            ok &= [r['proxy'] for r in rules[:len(expected)]] == expected
            if entry:
                ok &= entry['proxy'] in after
        if not ok or self.api('/configs')['mode'].lower() != 'rule':
            raise Problem('内核回读不符，不能确认路由。请关闭住宅并检查配置。')
        if text != self.config.read_text(encoding='utf-8-sig'):
            raise Problem('应用期间订阅发生变化，请刷新。')
        s['source'] = fingerprint(text) if s['enabled'] or self.process_guard(s) else ''
        self.live = live

    def execute(self, cmd, firefox_port=None):
        self.inspect()
        action = cmd['action']
        if action == 'read':
            return self.snapshot()
        s = dict(self.state)
        if cmd['rev'] != s['rev']:
            raise Problem('设置已在别处更新，请刷新。')
        if self.pending.exists() and action not in ('off','on'):
            raise Problem('上次切换未确认，请先关闭住宅或重新应用。')
        changed = False
        mutation = contextlib.nullcontext()
        if action == 'save':
            if s['enabled'] or self.live:
                raise Problem('更换代理前请先关闭住宅。')
            p = {k:cmd[k].strip() for k in ('type','server','port','username')}
            old = s['profile'] or {}
            p['password'] = cmd['password']
            if not p['password'] and all(old.get(k) == p[k] for k in p if k != 'password'):
                p['password'] = old.get('password', '')
            endpoint(p)
            s['profile'] = p
        elif action in ('add','change','remove'):
            path = cmd['path']
            if action in ('add','change'):
                if cmd.get('policy') not in ('original','residential'):
                    raise Problem('请选择有效的独立策略。')
                try:
                    path = routing.normalize(path)
                    if not Path(path).is_file() or Path(path).is_symlink():
                        raise ValueError()
                    path = routing.normalize(str(Path(path).resolve(strict=True)))
                except (ValueError,OSError):
                    raise Problem('请选择本机可识别的应用程序路径。')
                prior=next((a for a in s['apps'] if a['path'].lower()==path.lower()),None)
                if prior and action=='add':
                    raise Problem('该应用已在列表中。')
                if action=='change' and not prior:
                    raise Problem('未找到原应用，请刷新。')
                if prior and prior['policy']==cmd['policy']:
                    raise Problem('当前已经使用此策略。')
                if prior and prior.get('adapter')=='firefox':
                    mutation=firefox.change(s.pop('firefox'),False)
                app=dict(path=path,policy=cmd['policy'])
                if app['policy']=='residential':
                    if Path(path).name.lower()=='firefox.exe':
                        if not cmd.get('directory') or not firefox_port or s.get('firefox'):
                            raise Problem('请选择一个尚未绑定的 Firefox 配置目录。')
                        s['firefox']=dict(directory=cmd['directory'],port=firefox_port)
                        mutation=firefox.change(s['firefox'],True)
                        app.update(adapter='firefox',directory=cmd['directory'])
                    else:
                        app['adapter']='process'
                s['apps'] = ([app if a is prior else a for a in s['apps']] if prior
                             else s['apps'] + [app])
            else:
                s['apps'] = [a for a in s['apps'] if a['path'] != path]
                if len(s['apps']) == len(self.state['apps']):
                    raise Problem('未找到该应用，请刷新。')
                removed=next(a for a in self.state['apps'] if a['path']==path)
                if removed.get('adapter')=='firefox':
                    mutation=firefox.change(s.pop('firefox'),False)
            changed = s['enabled'] or self.process_guard(s) or self.process_guard(self.state)
        elif action == 'mode' and cmd['mode'] in ('rule','global'):
            s['mode'] = cmd['mode']
            changed = s['enabled']
        elif action in ('on','off'):
            s['enabled'] = action=='on'
            changed = True
        else:
            raise Problem('无效操作。')
        with mutation:
            if changed:
                self.apply(s, cmd.get('networks', []))
            s['rev'] += 1
            save_atomic(self.file, protect(json.dumps(s,ensure_ascii=False).encode('utf8')))
        if changed:
            self.pending.unlink(missing_ok=True)
        self.state = s
        return self.snapshot()


def run(cmd,port=None):
    import msvcrt
    folder = Path(os.environ['LOCALAPPDATA'])/'RelayHarbor'/'v2'
    folder.mkdir(parents=True,exist_ok=True)
    control.PREFIX = routing.TAG
    with (folder/'writer.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        engine=Engine(folder,control.call,control.CONFIG)
        reply=engine.execute(cmd,port)
        return reply,engine.state


if __name__ == '__main__':
    try:
        reply,_ = run(json.loads(sys.stdin.buffer.read()))
    except Problem as exc:
        reply = {'error':str(exc)}
    except Exception:
        reply = {'error':'操作未完成，请刷新检查实际路由和本地文件权限。'}
    sys.stdout.buffer.write(json.dumps(reply,ensure_ascii=False).encode('utf8'))
