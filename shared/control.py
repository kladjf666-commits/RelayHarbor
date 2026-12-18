"""Shared macOS/Windows controller. Only local Mihomo IPC, no network probes."""
import http.client, io, json, os, socket, sys, tempfile, urllib.parse
from pathlib import Path
import re, secrets

if sys.platform=='win32':
    import ctypes
    from ctypes import wintypes
    _k32=ctypes.WinDLL('kernel32',use_last_error=True)
    _INVALID_HANDLE=ctypes.c_void_p(-1).value
    _k32.WaitNamedPipeW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD]
    _k32.WaitNamedPipeW.restype=wintypes.BOOL
    _k32.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p]
    _k32.CreateFileW.restype=ctypes.c_void_p
    _k32.ReadFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
    _k32.ReadFile.restype=wintypes.BOOL
    _k32.WriteFile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
    _k32.WriteFile.restype=wintypes.BOOL
    _k32.CloseHandle.argtypes=[ctypes.c_void_p]
    _k32.CloseHandle.restype=wintypes.BOOL

    class _PipeReader(io.RawIOBase):
        # HTTPConnection closes its socket before a Connection: close response
        # body is read. Keep the pipe alive until HTTPResponse closes this reader.
        def close(self):
            if not self.closed:
                self._sock._release()
            super().close()
        def __init__(self,sock): self._sock=sock
        def readable(self): return True
        def readinto(self,b):
            n=len(b)
            if not n: return 0
            buf=(ctypes.c_char*n)()
            got=wintypes.DWORD(0)
            ok=_k32.ReadFile(self._sock._h,buf,n,ctypes.byref(got),None)
            if not ok:
                err=ctypes.get_last_error()
                if err in (109,232): return 0
                raise OSError(err,'ReadFile failed')
            count=got.value
            b[:count]=buf.raw[:count]
            return count

    class _NamedPipeSocket:
        def __init__(self,path):
            for _ in range(5):
                h=_k32.CreateFileW(path,0xC0000000,0,None,3,0,None)
                if h and h!=_INVALID_HANDLE:
                    self._h=h
                    self._refs=1
                    return
                err=ctypes.get_last_error()
                if err!=231 or not _k32.WaitNamedPipeW(path,1000):
                    raise OSError(err,'Cannot open named pipe')
            raise OSError(231,'Named pipe busy')
        def sendall(self,data):
            view=memoryview(data).tobytes()
            total=0
            while total<len(view):
                chunk=view[total:]
                written=wintypes.DWORD(0)
                if not _k32.WriteFile(self._h,chunk,len(chunk),ctypes.byref(written),None):
                    raise OSError(ctypes.get_last_error(),'WriteFile failed')
                if written.value==0: raise OSError('Short write on named pipe')
                total+=written.value
        def makefile(self,mode='rb',buffering=-1):
            self._refs+=1
            return io.BufferedReader(_PipeReader(self))
        def close(self):
            self._release()
        def _release(self):
            self._refs-=1
            if self._refs==0 and self._h:
                _k32.CloseHandle(self._h)
                self._h=None

    def _win_pipes():
        found=[]
        try:
            for name in sorted(os.listdir('\\\\.\\pipe\\')):
                if name.lower().startswith('verge-mihomo'):
                    found.append('\\\\.\\pipe\\'+name)
        except OSError:
            pass
        if r'\\.\pipe\verge-mihomo' not in found:
            found.append(r'\\.\pipe\verge-mihomo')
        return found

SERVICE_ROOT=Path('/var/run/clash-verge-service/users')

def unix_endpoint():
    import stat
    uid=os.getuid()
    primary=SERVICE_ROOT/str(uid)/'verge-mihomo.sock'
    try:
        info=primary.lstat()
        endpoint=primary
    except FileNotFoundError:
        endpoint=Path(tempfile.gettempdir())/'verge-mihomo.sock'
        info=endpoint.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=uid:
        raise ValueError('untrusted controller')
    return str(endpoint)

class Local(http.client.HTTPConnection):
    def connect(self):
        if sys.platform=='win32':
            last=None
            for pipe in _win_pipes():
                try:
                    self.sock=_NamedPipeSocket(pipe)
                    return
                except OSError as e:
                    last=e
            if isinstance(last,OSError) and last.errno in (2,3): raise FileNotFoundError()
            raise last or OSError('Cannot open verge-mihomo pipe')
        endpoint=unix_endpoint()
        self.sock=socket.socket(socket.AF_UNIX)
        self.sock.settimeout(6)
        self.sock.connect(endpoint)

def call(path, payload=None, *, method=None):
    c=Local('localhost')
    try:
        if method=='DELETE' and re.fullmatch(r'/connections/[A-Za-z0-9-]{1,128}',path):
            c.request('DELETE',path,headers={'Connection':'close'})
        elif method is not None: raise ValueError('invalid operation')
        elif payload is None: c.request('GET',path,headers={'Connection':'close'})
        else: c.request('PUT',path,json.dumps({'payload':payload},ensure_ascii=False).encode(),{'Content-Type':'application/json','Connection':'close'})
        resp=c.getresponse()
        if resp.status not in (200,204): raise ValueError()
        with resp:
            return json.loads(resp.read()) if payload is None and method is None else None
    finally: c.close()

# The disk copy belongs to Verge. Only the running core gets the extra hop.
SUPPORT=Path(os.environ['APPDATA']) if sys.platform=='win32' else Path.home()/'Library/Application Support'
VERGE=SUPPORT/'io.github.clash-verge-rev.clash-verge-rev'
RUNTIME=SUPPORT/('RelayHarbor' if sys.platform=='win32' else 'Firefox Oregon Relay')/'browser-switch'
CONFIG=VERGE/'clash-verge.yaml'
PREFERENCE=RUNTIME/'residential-mode'
PREFIX='__relayharbor_exit_'
PREVIOUS='__relayharbor_dial_'
OLD={'住宅助手 · 规则出口','住宅助手 · 全局前置','住宅助手 · 中转'}

def profile():
    file=RUNTIME/'residential.json'
    node=json.loads(file.read_bytes()) if file.exists() else json.loads(
        (VERGE/'oregon-private/node.yaml').read_bytes())['proxies'][0]
    kind=node['type']
    host=node['server']
    port=int(node['port'])
    if kind not in ('http','https','socks5') or not 1<=port<=65535 or not re.fullmatch(r'[a-zA-Z0-9.:-]+',host):
        raise ValueError('invalid residential endpoint')
    return {'type':'socks5' if kind=='socks5' else 'http','server':host,'port':port,
            'username':node.get('username',''),'password':node.get('password',''),
            'tls':kind=='https' or bool(node.get('tls')), 'udp':False}

def scalar(value):
    if value.startswith('"'): return json.loads(value)
    if value.startswith("'") and value.endswith("'"): return value[1:-1].replace("''","'")
    return value

def entries(block):
    for item in re.split(r'(?m)(?=^- )',block):
        if not item.strip(): continue
        name=re.search(r'(?m)^(?:- |  )name: (.+)$',item)
        if not item.startswith('- ') or not name: raise ValueError('invalid entry')
        yield scalar(name[1]),item,name

def native(text,settings):
    # Verge can patch the live mode without updating the generated YAML.
    text=text.rstrip()+'\n'
    for key in ('mode','mixed-port','port','socks-port','redir-port','tproxy-port',
                'allow-lan','ipv6','log-level','unified-delay','tcp-concurrent'):
        if key in settings:
            line=key+': '+json.dumps(settings[key])
            text,n=re.subn('(?m)^'+key+':.*$',lambda _:line,text)
            if not n: text+=line+'\n'
    if 'enable' in settings.get('tun',{}):
        enabled=json.dumps(settings['tun']['enable'])
        text=re.sub(r'(?m)(^tun:\n(?:[ -].*\n)*?  enable: ).*$',lambda m:m[1]+enabled,text)
    return text

# Verge emits block sequences with one scalar per rule. Preserve all unrelated
# sections verbatim, including credentials, DNS and provider configuration.
def block(text,key):
    return re.search(r'(?m)^'+re.escape(key)+r':[ \t]*([^\n]*)\n((?:[ -].*\n|\n)*)',text)

def body(text,key):
    m=block(text,key)
    if not m: return ''
    if m[1] not in ('','[]','{}','null'): raise ValueError('unsupported '+key)
    if m[1] and m[2].strip(): raise ValueError('invalid '+key)
    return m[2]

def replace_block(text,key,content):
    m=block(text,key)
    value=key+':\n'+content
    if not m: return text+value
    return text[:m.start()]+value+text[m.end():]

def quoted(value):
    return json.dumps(value,ensure_ascii=False)

def rule_list(data):
    rules=[]
    for line in data.splitlines():
        if not line.strip(): continue
        if not line.lstrip().startswith('- '): raise ValueError('unsupported rule')
        rule=scalar(line.lstrip()[2:].strip())
        if not rule or rule[0] in '>|': raise ValueError('multiline rule')
        rules.append(rule)
    return rules

def parse_rule(rule):
    # Mihomo's ParseRulePayload takes a final target for logic/regex, and
    # a third field for ordinary rules with optional src/no-resolve flags.
    fields=rule.split(',')
    kind=fields[0].strip().upper()
    if kind in ('MATCH','FINAL'):
        fields[0]='MATCH'
        idx=1
    elif kind in ('NOT','AND','OR','SUB-RULE','DOMAIN-REGEX','PROCESS-NAME-REGEX','PROCESS-PATH-REGEX'):
        idx=len(fields)-1
    else:
        idx=2
    if len(fields)<=idx or idx<1: raise ValueError('invalid rule')
    return fields,idx,fields[idx].strip()

BYPASS={'DIRECT','REJECT','REJECT-DROP','PASS','PASS-RULE','COMPATIBLE'}
BYPASS_TYPES={'direct','reject','rejectdrop','pass','passrule','compatible','dns','rematch'}

def is_proxy(name,db):
    if name in BYPASS: return False
    if name not in db or name.startswith(PREFIX): raise ValueError('unknown policy')
    return db[name].get('type','').lower() not in BYPASS_TYPES

def global_front(rules,db):
    # Prefer the subscription's catch-all policy. For subscriptions ending
    # in DIRECT/REJECT use an existing selector, then the native GLOBAL.
    targets=[]
    for rule in rules:
        fields,_,name=parse_rule(rule)
        if fields[0].strip().upper()=='SUB-RULE' or not is_proxy(name,db): continue
        if fields[0]=='MATCH': return name
        targets.append(name)
    for name in dict.fromkeys(targets):
        if db[name].get('type')=='Selector': return name
    for name,item in db.items():
        if name!='GLOBAL' and item.get('type')=='Selector' and item.get('now') not in BYPASS:
            return name
    return 'GLOBAL'

def filter_group(item):
    # include-all must not add residential outbounds to subscription health
    # checks or to their own dialer groups. Apply before provider expansion.
    if not re.search(r'(?m)^(?:- |  )include-all(?:-proxies)?: true$',item): return item
    m=re.search(r'(?m)^(?:- |  )filter: (.*)$',item)
    pattern=scalar(m[1]) if m else ''
    if pattern.startswith(('|','>')): raise ValueError('multiline filter')
    # Mihomo splits multiple independent regexes at a backtick.
    filters=[r'^(?!'+PREFIX+r')(?s:.*?)(?:'+part+')' for part in pattern.split(chr(96))]
    value=quoted(chr(96).join(filters))
    if m: return item[:m.start(1)]+value+item[m.end(1):]
    return item+'  filter: '+value+'\n'

class StaleSubscription(ValueError):
    """Verge has written the file but Mihomo still lists the previous profile."""

def browser_enabled():
    try: return (RUNTIME/'browser-mode').read_text(encoding='utf8').strip() in ('strict-clash','home-auto','home-strict')
    except (OSError,UnicodeError): return False

def new_listener():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    return dict(name='RelayHarbor-'+secrets.token_hex(8), type='http', listen='127.0.0.1',
                port=port,users=[dict(username='browser',password=secrets.token_hex(24))])

def wrap(text,db,exit_node,policy='rule',previous='rule',listener=None):
    if policy not in ('rule','global','browser') or previous not in ('rule','global'): raise ValueError()
    if any(token in text for token in (PREFIX,PREVIOUS,*OLD)): raise ValueError('old config')
    if not re.search(r'(?m)^profile:\n(?:  .*\n)*?  store-selected: true$',text):
        raise ValueError('enable selection persistence')
    groups=list(entries(body(text,'proxy-groups')))
    names={name for name,_,_ in groups}
    if (names | {'GLOBAL'})!={n for n,p in db.items() if 'all' in p}:
        raise StaleSubscription('stale group list')
    original=body(text,'proxies')
    for name,_,_ in entries(original):
        if name not in db or 'all' in db[name]: raise StaleSubscription('stale node list')
    group_text=''.join(filter_group(item) for _,item,_ in groups)
    if 'GLOBAL' not in names:
        current=db['GLOBAL']
        choices=[n for n in current['all'] if not n.startswith(PREFIX)]
        if current['type']!='Selector' or not choices: raise ValueError('unexpected GLOBAL')
        # Pin the existing built-in group's members before adding exit nodes.
        group_text+='- '+quoted(dict(name='GLOBAL',type='select',proxies=choices))+'\n'
    text=replace_block(text,'proxy-groups',group_text)
    exits={}
    def via(name):
        if name not in exits:
            tag=f'{PREFIX}{policy}_{previous}_{len(exits)}'
            exits[name]=dict(exit_node,name=tag,**{'dialer-proxy':name})
        return exits[name]['name']

    def redirect(rules,indent=''):
        result=[]
        for rule in rules:
            fields,i,name=parse_rule(rule)
            if fields[0].strip().upper()=='SUB-RULE' or not is_proxy(name,db):
                result.append(rule)
                continue
            fields[i]=via(name)
            result.append(','.join(fields))
            # Mihomo skips a non-UDP outbound for UDP. Catch that same
            # match before it can fall through to a later DIRECT or MATCH.
            fields[i]='REJECT'
            result.append(','.join(fields))
        return ''.join(indent+'- '+quoted(rule)+'\n' for rule in result)

    rules=rule_list(body(text,'rules'))
    if policy=='global' or listener is not None:
        front=global_front(rules,db)
        if not is_proxy(front,db): raise ValueError('no proxy')
    if listener is not None:
        listener['proxy']=via(front)
        existing=body(text,'listeners')
        # A separate loopback inbound, never a new selector or a routing rule.
        indent=re.match(r' *',existing.lstrip('\n'))[0]
        text=replace_block(text,'listeners',existing+indent+'- '+quoted(listener)+'\n')
    if policy=='global':
        rewritten='- NETWORK,TCP,'+via(front)+'\n- MATCH,REJECT\n'
    elif policy=='rule':
        rewritten=redirect(rules)
        sub=body(text,'sub-rules')
        if sub.strip():
            parts=re.split(r'(?m)(?=^  [^\s-].*:\s*$)',sub)
            updated=''
            for part in parts:
                if not part.strip(): continue
                key,sep,values=part.partition('\n')
                if not sep or not key.endswith(':'): raise ValueError('invalid sub-rule')
                updated+=key+'\n'+redirect(rule_list(values),'  ')
            text=replace_block(text,'sub-rules',updated)
    if not exits: raise ValueError('no proxy targets')
    if policy!='browser':
        text=replace_block(text,'rules',rewritten)
    text=replace_block(text,'proxies',original+''.join('- '+quoted(p)+'\n' for p in exits.values()))
    updated,count=re.subn(r'(?m)^mode:.*$','mode: rule',text)
    return updated if count else 'mode: rule\n'+updated

def active(db):
    tags=[name for name in db if name.startswith(PREFIX)]
    if not tags: return None
    modes=set()
    for tag in tags:
        m=re.fullmatch(PREFIX+r'(rule|global|browser)_(rule|global)_\d+',tag)
        if not m or db[tag].get('dialer-proxy') not in db: raise ValueError('invalid exit')
        modes.add(m.groups())
    private=set(tags)
    if len(modes)!=1 or any(private.intersection(p.get('all',[])) for p in db.values()):
        raise ValueError('invalid exit membership')
    return (*modes.pop(),db[tags[0]]['dialer-proxy'])

def preference():
    try:
        value=PREFERENCE.read_text(encoding='ascii').strip()
        return value if value in ('rule','global') else None
    except FileNotFoundError: return None

def private_write(path, value):
    # No partially-written or temporarily world-readable listener secrets.
    with tempfile.NamedTemporaryFile('w', encoding='ascii',dir=path.parent,
                                     delete=False) as out:
        tmp=Path(out.name)
        try:
            out.write(value)
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

def remember(policy):
    if policy is None:
        PREFERENCE.unlink(missing_ok=True)
    else:
        private_write(PREFERENCE,policy)

def status(mode,live):
    if not live:
        if preference(): return 'pending'
        return 'mode' if mode not in ('rule','global') else 'off'
    if live[0]=='browser': return 'browser_only' if mode=='rule' else 'mode'
    if mode!='rule': return 'bypass'
    if live[0]=='global': return 'global_on|'+live[2]
    return 'on'

def select(action):
    # Serialize the GUI and the background subscription observer. A status
    # read never changes the selection, preference, or running configuration.
    if action=='read': return apply_action(action)
    with (RUNTIME/'residential.lock').open('a+b') as lock:
        if sys.platform=='win32':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        return apply_action(action)

def apply_action(action):
    if action not in ('read','rule','global','off','refresh'): raise ValueError('unknown action')
    settings=call('/configs')
    mode=settings['mode'].lower()
    db=call('/proxies')['proxies']
    if OLD.intersection(db) or any(n.startswith(PREVIOUS) for n in db): return 'legacy'
    live=active(db)
    if action=='read': return status(mode,live)
    entry=RUNTIME/'browser-route.json'
    protected=browser_enabled()
    if action=='refresh':
        if live and live[0]!='browser':
            if live[0]=='global' or not protected or entry.is_file(): return status(mode,live)
            action=live[0]
        elif live:
            if protected and entry.is_file(): return status(mode,live)
            action='browser' if protected else 'off'
        else:
            action=preference() or ('browser' if protected else None)
            if not action: return status(mode,None)
        if action=='browser' and mode!='rule': return 'mode'
    if action=='off' and protected:
        action='browser'
    if action=='off' and not live:
        remember(None)
        return status(mode,None)
    if action!='off' and mode not in ('rule','global'): return 'mode'
    original=live[1] if live else mode
    if action=='off' and mode=='rule': settings['mode']=original
    source=CONFIG.read_text(encoding='utf-8-sig')
    base=native(source,settings)
    if any(n in base for n in OLD): return 'legacy'
    try:
        listener=None if action=='off' else new_listener()
        payload=base if action=='off' else wrap(base,db,profile(),action,original,listener)
    except StaleSubscription:
        return 'stale'
    except ValueError:
        return 'unsupported'
    if source!=CONFIG.read_text(encoding='utf-8-sig'): return 'stale'
    call('/configs?force=false',payload)
    try:
        after=call('/proxies')['proxies']
        result=active(after)
        if listener and (not result or listener['proxy'] not in after):
            raise ValueError('missing residential route')
        if result and action!='off':
            # Verify actual membership, not just the generated YAML. Dynamic
            # provider contents may legitimately change during a reload.
            before_groups={n for n,p in db.items() if 'all' in p}
            if before_groups!={n for n,p in after.items() if 'all' in p}:
                raise ValueError('unexpected group changes')
            if not block(source,'proxy-providers'):
                if any(db[n]['all']!=after[n]['all'] for n in before_groups):
                    raise ValueError('unexpected member changes')
    except ValueError:
        # Never leave helper nodes in the user's selectors or health checks.
        if action!='off' and source==CONFIG.read_text(encoding='utf-8-sig'):
            call('/configs?force=false',base)
        raise
    current=call('/configs')['mode'].lower()
    if listener:
        private_write(entry,json.dumps(listener))
    else:
        entry.unlink(missing_ok=True)
    if (action=='off' and not result) or action=='browser':
        remember(None)
    elif result and result[0]==action and current=='rule':
        remember(action)
    return status(current,result)

def mixed_port():
    port=int(call('/configs')['mixed-port'])
    if not 1<=port<=65535 or port==18758: raise ValueError('invalid mixed port')
    return port

def finish_mac_upgrade():
    """Only retire the staged legacy helper after Verge has dropped its routes."""
    import subprocess
    marker=RUNTIME/'legacy-gateway.pid'
    if sys.platform!='darwin' or not marker.is_file():
        return False
    pid=marker.read_text(encoding='ascii').strip()
    if not pid.isdecimal() or int(pid)<=1:
        raise ValueError('invalid upgrade marker')
    job=f'gui/{os.getuid()}/local.oregon.browser-switch'
    def launch(*args):
        return subprocess.run(['/bin/launchctl',*args,job],check=True,timeout=10,
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout
    status=launch('print').decode('utf8','replace')
    if re.search(r'(?m)^\s*pid = '+re.escape(pid)+r'$',status) is None:
        # The old process already exited, e.g. at logout.
        marker.unlink(missing_ok=True)
        return False
    if any(name in CONFIG.read_text(encoding='utf-8-sig') for name in OLD):
        return False
    if select('read')!='off':
        return False
    launch('kickstart','-k')
    marker.unlink(missing_ok=True)
    return True

if __name__=='__main__':
    try:
        action=sys.argv[1]
        if action=='panel' and sys.platform=='darwin':
            result=select('read')
            if result=='off': finish_mac_upgrade()
        else:
            result=select(action)
    except Exception: result='missing'
    sys.stdout.buffer.write(result.encode('utf-8'))
