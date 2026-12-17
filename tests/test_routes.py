"""Offline routing tests. No node switching, network requests or user profiles."""
import unittest, json, tempfile
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
from shared import control as c

FIXTURE="""mode: global
profile:
  store-selected: true
tun:
  enable: false
proxies:
- name: '节点 1X'
  type: http
  server: 127.0.0.1
  port: 30001
proxy-groups:
- name: 订阅
  type: select
  proxies:
  - 节点 1X
- name: 视频
  type: select
  proxies:
  - 订阅
rules:
- DOMAIN,local.invalid,DIRECT
- DOMAIN,blocked.invalid,REJECT
- DOMAIN-SUFFIX,media.invalid,视频
- IP-CIDR,192.0.2.0/24,节点 1X,no-resolve
- MATCH,订阅
"""
EXIT={'type':'http','server':'127.0.0.1','port':30002,'udp':False}

def exits(text):
    return [json.loads(l[2:]) for l in c.body(text,'proxies').splitlines() if l.startswith('- {')]

class Routing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for key,value in dict(CONFIG=root/'test.yaml',RUNTIME=root,PREFERENCE=root/'mode').items():
            mock=patch.object(c,key,value)
            mock.start()
            self.addCleanup(mock.stop)
        c.CONFIG.write_text(FIXTURE,encoding='utf8')
        (root/'residential.json').write_text(json.dumps(EXIT),encoding='utf8')
        self.db={'GLOBAL':{'type':'Selector','all':['DIRECT','REJECT','节点 1X','订阅','视频']},
                 '订阅':{'type':'Selector','all':['节点 1X']},
                 '视频':{'type':'Selector','all':['订阅']},'节点 1X':{'type':'Http'}}

    def test_original_groups_nodes_and_health_checks_untouched(self):
        base=c.native(FIXTURE,{'mode':'global','tun':{'enable':False}})
        out=c.wrap(base,self.db,EXIT)
        self.assertTrue(c.body(out,'proxies').startswith(c.body(base,'proxies')))
        self.assertTrue(c.body(out,'proxy-groups').startswith(c.body(base,'proxy-groups')))
        glob=json.loads(c.body(out,'proxy-groups').splitlines()[-1][2:])
        self.assertEqual(glob['name'],'GLOBAL')
        self.assertEqual(glob['proxies'],self.db['GLOBAL']['all'])
        self.assertIn('mode: rule',out)
        self.assertIn('  enable: false',out)
        self.assertNotIn(c.PREFIX,c.body(out,'proxy-groups'))

    def test_all_proxy_targets_and_udp_guard(self):
        out=c.wrap(FIXTURE,self.db,EXIT)
        links={p['dialer-proxy']:p['name'] for p in exits(out)}
        self.assertEqual(set(links),{'订阅','视频','节点 1X'})
        self.assertEqual(c.rule_list(c.body(out,'rules')),[
            'DOMAIN,local.invalid,DIRECT','DOMAIN,blocked.invalid,REJECT',
            'DOMAIN-SUFFIX,media.invalid,'+links['视频'],'DOMAIN-SUFFIX,media.invalid,REJECT',
            'IP-CIDR,192.0.2.0/24,'+links['节点 1X']+',no-resolve','IP-CIDR,192.0.2.0/24,REJECT,no-resolve',
            'MATCH,'+links['订阅'],'MATCH,REJECT'])

    def test_automatic_groups_and_providers(self):
        extra="""- name: 自动选择
  type: url-test
  include-all: true
  filter: '^(HK|JP)'
- name: 故障转移
  type: fallback
  use:
  - provider
proxy-providers:
  provider:
    type: inline
    payload: []
rules:
- DOMAIN,x.invalid,自动选择
- DOMAIN,y.invalid,故障转移
"""
        self.db.update({'自动选择':{'type':'URLTest','all':['节点 1X']},
                        '故障转移':{'type':'Fallback','all':['节点 1X']}})
        out=c.wrap(FIXTURE.replace('rules:\n',extra),self.db,EXIT)
        self.assertEqual(len(exits(out)),5)
        self.assertIn('^(?!'+c.PREFIX,out)
        self.assertIn('^(HK|JP)',out)
        self.assertIn('  use:\n  - provider',out)

    def test_logic_subrules_repeated_targets(self):
        text=FIXTURE.replace('rules:\n','''sub-rules:
  分流:
  - DOMAIN,test.invalid,视频
  - MATCH,REJECT-DROP
rules:
- SUB-RULE,(NETWORK,TCP),分流
- AND,((NETWORK,TCP),(DST-PORT,443)),视频
- RULE-SET,example,视频,no-resolve
- DOMAIN-REGEX,a{1,2},视频
''')
        out=c.wrap(text,self.db,EXIT)
        self.assertEqual(len(exits(out)),3)
        tag=next(p['name'] for p in exits(out) if p['dialer-proxy']=='视频')
        self.assertIn('SUB-RULE,(NETWORK,TCP),分流',out)
        self.assertIn('DOMAIN,test.invalid,'+tag,out)
        self.assertIn('RULE-SET,example,'+tag+',no-resolve',out)
        self.assertIn('DOMAIN-REGEX,a{1,2},'+tag,out)
        self.assertIn('MATCH,REJECT-DROP',out)

    def test_effective_global_and_existing_global(self):
        base=FIXTURE.replace('rules:', '- name: GLOBAL\n  type: select\n  proxies: [订阅]\nrules:')
        out=c.wrap(base,self.db,EXIT,'global','global')
        self.assertEqual(c.body(base,'proxy-groups'),c.body(out,'proxy-groups'))
        self.assertEqual(len(exits(out)),1)
        self.assertEqual(exits(out)[0]['dialer-proxy'],'订阅')
        self.assertEqual(c.rule_list(c.body(out,'rules')),['NETWORK,TCP,'+exits(out)[0]['name'],'MATCH,REJECT'])
        self.assertIn('mode: rule',out)

    def test_subscription_without_catchall_proxy(self):
        text=FIXTURE.replace('MATCH,订阅','MATCH,DIRECT')
        out=c.wrap(text,self.db,EXIT,'global')
        self.assertEqual(exits(out)[0]['dialer-proxy'],'视频')

    def test_subscription_with_only_inline_provider(self):
        text=FIXTURE.replace(c.body(FIXTURE,'proxies'),'').replace('proxies:\nproxy-groups:', 'proxies: []\nproxy-groups:')
        text=text.replace('  proxies:\n  - 节点 1X','  use:\n  - provider').replace('节点 1X,no-resolve','订阅,no-resolve')
        out=c.wrap(text,self.db,EXIT)
        self.assertEqual(len(exits(out)),2)

    def test_unknown_target_never_writes(self):
        c.CONFIG.write_text(FIXTURE.replace('MATCH,订阅','MATCH,missing'),encoding='utf8')
        replies={'/configs':{'mode':'global'},'/proxies':{'proxies':self.db}}
        with patch.object(c,'call',replies.__getitem__):
            self.assertEqual(c.select('rule'),'unsupported')
            self.assertEqual(c.select('read'),'off')
            self.assertEqual(c.select('refresh'),'off')
        self.assertIsNone(c.preference())

    def test_no_subscription_groups_required(self):
        text=FIXTURE.split('proxy-groups:')[0]+'rules:\n- MATCH,节点 1X\n'
        db={'节点 1X':self.db['节点 1X'],'GLOBAL':{'type':'Selector','all':['DIRECT','节点 1X']}}
        out=c.wrap(text,db,EXIT,'global')
        self.assertEqual(exits(out)[0]['dialer-proxy'],'节点 1X')
        self.assertEqual(len(c.body(out,'proxy-groups').splitlines()),1)

    def test_stale_and_cancelled_refresh_do_not_write(self):
        replies={'/configs':{'mode':'rule'},'/proxies':{'proxies':self.db}}
        c.remember('rule')
        c.CONFIG.write_text(FIXTURE.replace('订阅','更新中'),encoding='utf8')
        with patch.object(c,'call',replies.__getitem__):
            self.assertEqual(c.select('refresh'),'stale')
            self.assertEqual(c.select('off'),'off')
            self.assertEqual(c.select('refresh'),'off')

    def test_unexpected_selector_members_are_rolled_back(self):
        calls=[]
        def request(path,payload=None):
            if path=='/configs': return {'mode':'global'}
            if path=='/proxies':
                result=deepcopy(self.db)
                if calls:
                    for proxy in exits(calls[0]): result[proxy['name']]=proxy
                    result['视频']['all']=[]
                return {'proxies':result}
            self.assertEqual(path,'/configs?force=false')
            calls.append(payload)
        with patch.object(c,'call',request), self.assertRaises(ValueError):
            c.select('rule')
        self.assertEqual(len(calls),2)
        self.assertEqual(c.body(calls[1],'rules'),c.body(FIXTURE,'rules'))
        self.assertIsNone(c.preference())

    def test_read_only_status_and_bypass(self):
        tag=c.PREFIX+'global_global_0'
        db={**self.db,tag:{'dialer-proxy':'订阅'}}
        replies={'/configs':{'mode':'global'},'/proxies':{'proxies':db}}
        with patch.object(c,'call',replies.__getitem__):
            self.assertEqual(c.select('read'),'bypass')
            db['订阅']['all'].append(tag)
            with self.assertRaises(ValueError): c.select('read')

    def test_legacy_requires_reload(self):
        for name in ('住宅助手 · 规则出口',c.PREVIOUS+'0'):
            replies={'/configs':{'mode':'rule'},'/proxies':{'proxies':{name:{}}}}
            with patch.object(c,'call',replies.__getitem__):
                self.assertEqual(c.select('read'),'legacy')

    def test_refresh_new_subscription_and_restore(self):
        # A fresh fixed subscription. No previous group name is present.
        db=json.loads(json.dumps(self.db,ensure_ascii=False).replace('订阅','新线路'))
        text=FIXTURE.replace('订阅','新线路')
        c.CONFIG.write_text(text,encoding='utf8')
        c.remember('global')
        live=deepcopy(db)
        settings={'mode':'global','mixed-port':18080}
        writes=[]
        def request(path,payload=None):
            if path=='/configs': return dict(settings)
            if path=='/proxies': return {'proxies':deepcopy(live)}
            self.assertEqual(path,'/configs?force=false')
            writes.append(payload)
            live.clear()
            live.update(db)
            settings['mode']='rule' if 'mode: rule' in payload else 'global'
            for node in exits(payload): live[node['name']]=node
        with patch.object(c,'call',request):
            self.assertEqual(c.select('read'),'pending')
            self.assertEqual(c.select('refresh'),'global_on|新线路')
            self.assertEqual(c.select('refresh'),'global_on|新线路')
            self.assertEqual(len(writes),1)
            self.assertEqual(c.select('rule'),'on')
            self.assertEqual(c.select('off'),'off')
            self.assertEqual(c.select('refresh'),'off')
            self.assertEqual(settings['mode'],'global')
            self.assertEqual(c.mixed_port(),18080)
        self.assertEqual(c.body(writes[-1],'rules'),c.body(text,'rules'))
        self.assertEqual(c.CONFIG.read_text(encoding='utf8'),text)
        self.assertIsNone(c.preference())
