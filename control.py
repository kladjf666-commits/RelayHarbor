"""Read or select one local Mihomo group. No external HTTP connections."""
import http.client, json, os, socket, sys, tempfile, urllib.parse
from pathlib import Path
GROUP='住宅助手 · 规则出口'
RELAY='住宅助手 · 中转'
class Local(http.client.HTTPConnection):
    def connect(self):
        secure=Path('/var/run/clash-verge-service/users')/str(os.getuid())/'verge-mihomo.sock'
        path=secure if secure.is_socket() else Path(tempfile.gettempdir())/'verge-mihomo.sock'
        if not path.is_socket() or path.stat().st_uid!=os.getuid(): raise ValueError()
        self.sock=socket.socket(socket.AF_UNIX)
        self.sock.settimeout(1)
        self.sock.connect(str(path))
def call(path, choice=None):
    c=Local('localhost')
    try:
        if choice is None: c.request('GET',path)
        else: c.request('PUT',path,json.dumps({'name':choice}).encode(),{'Content-Type':'application/json'})
        resp=c.getresponse()
        if resp.status not in (200,204): raise ValueError()
        return json.loads(resp.read()) if choice is None else None
    finally: c.close()
def select(action):
    path='/proxies/'+urllib.parse.quote(GROUP)
    data=call(path)
    upstream,relay=data['all']
    if relay!=RELAY or data['now'] not in data['all']: raise ValueError()
    if call('/configs')['mode'].lower()!='rule': return 'mode'
    if action in ('on','off'):
        name=relay if action=='on' else upstream
        call(path,name)
        if call(path)['now']!=name: raise ValueError()
        return action
    return 'on' if data['now']==relay else 'off'
if __name__=='__main__':
    try: print(select(sys.argv[1]))
    except Exception: print('missing')
