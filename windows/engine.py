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
import guard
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
    return fingerprint(json.dumps([(r['type'],r.get('payload'),r['proxy']) +
                                    ((True,) if (r.get('extra') or {}).get('disabled') else ()) for r in items]))


class Engine:
    def __init__(self, folder, api, config, standby=None):
        self.file = folder/'state.bin'
        self.pending = folder/'applying'
        self.api, self.config = api, config
        self.standby = standby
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

    def deny(self, targets):
        """Replace volatile policy with deny-only overrides and retire existing app flows."""
        try:
            self.ensure_denied(targets)
        finally:
            guard.close_connections(self.api,targets)
        settings=self.api('/configs')
        return (settings['mode'].lower()=='rule' and settings.get('find-process-mode')=='always'
                and guard.rejected(self.api('/rules')['rules'],targets))

    def ensure_denied(self, targets):
        settings=self.api('/configs')
        items=self.api('/rules')['rules']
        if (settings.get('mode','').lower()!='rule' or settings.get('find-process-mode')!='always'
                or not guard.rejected(items,targets)):
            text=self.config.read_text(encoding='utf-8-sig')
            base=control.native(guard.clean(text),dict(settings,mode='rule'))
            apps=[dict(path=path,policy='residential',adapter='process') for path in targets]
            payload=routing.compile_policy(base,{},None,'off',apps)
            if text!=self.config.read_text(encoding='utf-8-sig'):
                raise Problem('Verge 配置正在变化，无法确认阻断。')
            self.api('/configs?force=false',payload)

    @staticmethod
    def valid_exit(s,db):
        if not s['enabled']:
            return True
        proxy=(s.get('entry') or {}).get('proxy')
        node=db.get(proxy,{})
        if (not proxy or not proxy.startswith(routing.TAG)
                or node.get('type','').lower() not in ('http','socks5')
                or not node.get('dialer-proxy') or node.get('dialer-proxy')!=s.get('front')):
            return False
        routing.check_front(node['dialer-proxy'],db)
        return True

    def snapshot(self):
        s = self.state
        p = dict(s['profile'] or {})
        p['hasPassword'] = bool(p.pop('password', ''))
        live = self.live[0] if self.live else 'off'
        wanted = s['mode'] if s['enabled'] else 'off'
        synced = self.ready and live == wanted and not self.pending.exists()
        targets=guard.paths(s['apps'])
        protected=False
        locked=False
        callback=False
        try:
            if self.ready and (s['enabled'] or targets):
                text=self.config.read_text(encoding='utf-8-sig')
                protected=bool(targets and self.standby and self.standby.matches(text,targets))
                rules=self.api('/rules')['rules'] if synced else []
                synced = (synced and s['source']==fingerprint(text)
                          and (not targets or ((not self.standby or protected)
                               and self.settings.get('find-process-mode')=='always'
                               and self.valid_exit(s,self.db)))
                          and s.get('rules')==rule_signature(rules))
                if synced and s['enabled']:
                    callback=routing.callback_loaded(rules,control.native(text,self.settings),s.get('entry'))
        except Exception:
            synced=False
        info = self.error
        if targets and not synced:
            try:
                locked=self.deny(targets)
                if locked:
                    live='off'
            except Exception:
                locked=False
            if locked:
                info=('已拒绝 Clash 识别到的仅住宅应用连接。'+
                      ('请核对前置节点，在运行详情重新应用。' if protected else
                       '请在运行详情应用保护，写入 Verge 重载拒绝规则。'))
            else:
                info='无法确认阻断，请暂停仅住宅应用。'+(info or '请检查 Clash 控制接口。')
        elif not synced and not info:
            info = '运行配置已变化，请重新应用或关闭住宅。'
        elif synced and s['enabled'] and not callback:
            info = '当前仍在使用旧路由。请在运行详情点「重新应用」，再从桌面应用发起登录。'
        return dict(rev=s['rev'], enabled=s['enabled'], pending=self.pending.exists(),locked=locked,
                    guarded=protected,hasProcessGuard=bool(targets),callbackReady=callback,
                    mode=s['mode'], ready=self.ready,
                    active=live, synced=synced, message=info, profile=p, apps=s['apps'],
                    tun=bool(((getattr(self,'settings',None) or {}).get('tun') or {}).get('enable')))

    @staticmethod
    def process_guard(s):
        return any(a.get('adapter')=='process' for a in s['apps'])

    def apply(self, s, networks, transaction):
        if not self.ready:
            raise Problem(self.error)
        text = self.config.read_text(encoding='utf-8-sig')
        mode = s['mode'] if s['enabled'] else 'off'
        base = control.native(guard.clean(text), self.settings)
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
        previous=guard.paths(self.state['apps'])
        targets=guard.paths(s['apps'])
        if self.standby and (previous or targets):
            self.standby.install(targets,transaction)
            updated=self.config.read_text(encoding='utf-8-sig')
            if guard.clean(updated).rstrip()!=guard.clean(text).rstrip():
                raise Problem('Verge 运行配置已更换，请重新应用。')
            text=updated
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
            if s['enabled']:
                ok &= routing.callback_loaded(rules,base,entry)
                rules=rules[2:]
            expected=[]
            for app in s['apps']:
                if app['policy']=='original' and s['enabled']:
                    expected.extend([('subrules','(PROCESS-PATH,'+app['path']+')',routing.ORIGINAL),
                                     ('processpath',app['path'],'REJECT')])
                elif app.get('adapter')=='process':
                    if s['enabled']:
                        expected.append(('processpath',app['path'],entry['proxy']))
                    expected.append(('processpath',app['path'],'REJECT'))
            ok &= len(rules)>=len(expected)
            for r,(kind,path,proxy) in zip(rules,expected):
                ok &= (r['type'].lower()==kind and r['proxy']==proxy and
                       r.get('payload','').casefold()==path.casefold() and not (r.get('extra') or {}).get('disabled'))
            if entry:
                ok &= entry['proxy'] in after
        if targets:
            s['front']=control.global_front(control.rule_list(control.body(base,'rules')),self.db) if entry else None
            ok &= self.valid_exit(s,after)
            ok &= self.api('/configs').get('find-process-mode')=='always'
            guard.close_connections(self.api,targets)
        if not ok or self.api('/configs')['mode'].lower() != 'rule':
            raise Problem('内核回读不符，不能确认路由。请关闭住宅并检查配置。')
        if text != self.config.read_text(encoding='utf-8-sig'):
            raise Problem('应用期间订阅发生变化，请刷新。')
        s['source'] = fingerprint(text) if s['enabled'] or self.process_guard(s) else ''
        self.settings=self.api('/configs')
        self.db=after
        self.live = live

    def execute(self, cmd, firefox_port=None):
        self.inspect()
        action = cmd['action']
        if action in ('read','watch'):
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
        try:
            with contextlib.ExitStack() as transaction:
                with mutation:
                    if changed:
                        self.apply(s, cmd.get('networks', []), transaction)
                    s['rev'] += 1
                    save_atomic(self.file, protect(json.dumps(s,ensure_ascii=False).encode('utf8')))
                transaction.pop_all()
        except Exception as exc:
            previous=guard.paths(self.state['apps'])
            if changed and previous:
                with contextlib.suppress(Exception):
                    self.deny(previous)
            if isinstance(exc,guard.Conflict):
                raise Problem(str(exc)) from exc
            raise
        if changed:
            self.pending.unlink(missing_ok=True)
        self.state = s
        return self.snapshot()


class Runtime:
    """Explicit session dependencies; no controller or profile discovery is implicit."""

    def __init__(self, folder, api, config, standby=None):
        self.folder = Path(folder)
        self.api = api
        self.config = Path(config)
        self.standby = standby

    def execute(self, cmd, port=None):
        import msvcrt
        folder = self.folder
        folder.mkdir(parents=True, exist_ok=True)
        control.PREFIX = routing.TAG
        with (folder/'writer.lock').open('a+b') as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            engine = Engine(folder, self.api, self.config, self.standby)
            reply = engine.execute(cmd, port)
            return reply, engine.state


class LegacyRuntime(Runtime):
    """The old Verge adapter, constructed only by the legacy entry point."""

    def __init__(self):
        folder = Path(os.environ['LOCALAPPDATA'])/'RelayHarbor'/'v2'
        super().__init__(folder, control.call, control.CONFIG,
                         guard.Standby(control.CONFIG))


def legacy_runtime():
    return LegacyRuntime()


def run(cmd, port=None, *, runtime=None):
    runtime = runtime or legacy_runtime()
    return runtime.execute(cmd, port)


if __name__ == '__main__':
    try:
        reply,_ = run(json.loads(sys.stdin.buffer.read()))
    except Problem as exc:
        reply = {'error':str(exc)}
    except Exception:
        reply = {'error':'操作未完成，请刷新检查实际路由和本地文件权限。'}
    sys.stdout.buffer.write(json.dumps(reply,ensure_ascii=False).encode('utf8'))
