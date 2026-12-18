"""Synthetic Verge files and in-process controller fixtures only."""
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'windows'),str(root/'shared')]
import guard
import engine
import routing

EXE=r'C:\Program Files (x86)\测试\sample.exe'
BASE='mode: rule\nrules:\n- MATCH,DIRECT\n'
SCRIPT='// passthrough\nfunction main(config) {\n  return config;\n}\n'


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.standby=guard.Standby(self.root/'clash-verge.yaml')
        self.standby.file.parent.mkdir()
        self.standby.file.write_bytes(SCRIPT.replace('\n','\r\n').encode('utf-8-sig'))
        self.standby.config.write_bytes(BASE.encode())

    def test_install_rollback_and_uninstall(self):
        files=(self.standby.file,self.standby.config)
        original=[p.read_bytes() for p in files]
        with ExitStack() as tx:
            self.standby.install([EXE],tx)
            self.assertTrue(self.standby.matches(self.standby.config.read_text(encoding='utf8'),[EXE]))
            self.assertFalse(self.standby.matches(BASE,[EXE]))
            installed=[p.read_bytes() for p in files]
            self.standby.install([EXE],tx)
            self.assertEqual([p.read_bytes() for p in files],installed)
            tx.pop_all()
        with ExitStack() as tx:
            self.standby.install([],tx)
            self.assertEqual([p.read_bytes() for p in files],original)
        with ExitStack() as tx:
            self.standby.install([],tx)
            tx.pop_all()
        self.assertEqual([p.read_bytes() for p in files],original)

    def test_conflict_does_not_overwrite(self):
        original=self.standby.file.read_bytes()
        self.standby.config.write_bytes(b'find-process-mode: unsupported\n'+BASE.encode())
        with self.assertRaises(guard.Conflict), ExitStack() as tx:
            self.standby.install([EXE],tx)
        self.assertEqual(self.standby.file.read_bytes(),original)
        custom='function main(config){config.mode="direct";return config;}'
        with self.assertRaises(guard.Conflict):
            guard.script(custom,[EXE])
        with self.assertRaises(guard.Conflict):
            guard.script(guard.script(SCRIPT,[EXE]).replace('MATCH,REJECT','MATCH,DIRECT'),[])

    def test_existing_lookup_and_verge_format(self):
        for before in ('strict','always','off'):
            base='find-process-mode: '+before+'\n'+BASE
            candidate=guard.cache(base,[EXE])
            self.assertEqual(guard.cache(candidate,[EXE]),candidate)
            self.assertEqual(guard.clean(candidate),base)
        regenerated=('find-process-mode: always\nsub-rules:\n  RH_Only_Deny:\n  - MATCH,REJECT\n'
                     'rules:\n- '+guard.rules([EXE])[0]+'\n- MATCH,DIRECT\n')
        self.assertEqual(guard.clean(regenerated),'find-process-mode: always\nrules:\n- MATCH,DIRECT\n')

    @unittest.skipUnless(shutil.which('node'),'local Node runtime unavailable')
    def test_verge_main(self):
        opts=dict(rules=['MATCH,Original'],**{'sub-rules':{'other':['MATCH,DIRECT']}})
        js=guard.script(SCRIPT,[EXE])+'\nconsole.log(JSON.stringify(main('+json.dumps(opts)+')))'
        result=json.loads(subprocess.check_output(['node','-e',js],timeout=6))
        self.assertEqual(result['rules'],guard.rules([EXE])+opts['rules'])
        self.assertEqual(result['sub-rules'][guard.GROUP],['MATCH,REJECT'])
        self.assertEqual(result['sub-rules']['other'],['MATCH,DIRECT'])
        self.assertEqual(result['find-process-mode'],'always')

    def test_only_identified_target_flows_closed(self):
        commands=[]
        def api(path,method=None):
            if path=='/connections':
                return dict(connections=[dict(id=str(i),metadata=dict(processPath=p))
                                         for i,p in enumerate([EXE.upper(),r'D:\sample.exe',None,EXE.replace('\\','/')])])
            commands.append((method,path))
        guard.close_connections(api,[EXE])
        self.assertEqual(commands,[('DELETE','/connections/0'),('DELETE','/connections/3')])

    def test_controller_loss_never_claims_protection(self):
        def offline(*args,**kwargs):
            raise OSError('offline')
        e=engine.Engine(self.root,offline,self.standby.config,self.standby)
        e.state['apps']=[dict(path=EXE,policy='residential',adapter='process')]
        result=e.execute(dict(action='watch'))
        self.assertTrue(result['hasProcessGuard'])
        self.assertFalse(result['locked'] or result['synced'])
        self.assertIn('无法确认阻断',result['message'])

    def test_one_failed_delete_still_attempts_remaining_connections(self):
        calls=[]
        def api(path,method=None):
            if path=='/connections':
                return dict(connections=[dict(id=i,metadata=dict(processPath=EXE)) for i in ('a','b')])
            calls.append(path)
            if path.endswith('/a'):
                raise OSError('failed')
        with self.assertRaises(ValueError):
            guard.close_connections(api,[EXE])
        self.assertEqual(calls,['/connections/a','/connections/b'])

    def test_disabled_or_changed_path(self):
        rule=dict(type='ProcessPath',payload=EXE,proxy='REJECT')
        self.assertTrue(guard.rejected([rule],[EXE]))
        self.assertFalse(guard.rejected([rule],[r'D:\sample.exe']))
        disabled=dict(rule,extra={'disabled':True})
        self.assertFalse(guard.rejected([disabled],[EXE]))
        self.assertNotEqual(engine.rule_signature([rule]),engine.rule_signature([disabled]))

    def test_front_switch_to_direct_is_not_healthy(self):
        proxy=routing.TAG+'example'
        state=dict(enabled=True,entry=dict(proxy=proxy),front='Select')
        db={proxy:{'type':'Http','dialer-proxy':'Select'},
            'Select':{'type':'Selector','all':['Front','DIRECT'],'now':'Front'},
            'Front':{'type':'Http'}}
        self.assertTrue(engine.Engine.valid_exit(state,db))
        db['Select']['now']='DIRECT'
        with self.assertRaises(ValueError):
            engine.Engine.valid_exit(state,db)
