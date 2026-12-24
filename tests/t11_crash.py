"""T11 offline, isolated backend process crash probes against an extracted package."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PY = [sys.executable, '-I', '-B', '-S', '-X', 'utf8']
PHASES = ('starting', 'applying', 'revoked', 'deny-loaded', 'loaded', 'readback', 'connected')


def crash(pkg, root, phase):
    sys.path.insert(0, str(pkg))
    import standalone
    import core_api
    assert Path(standalone.__file__).resolve().parent == pkg
    s = standalone.StandaloneSession(standalone.default_core_path(), data_root=root)
    source = root / 'fixture.yaml'
    source.write_text('proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 39002}\nrules:\n- MATCH,REJECT\n', encoding='utf8')
    assert s.import_local(source)['status'] == 'imported'

    def stop(label):
        if phase == label:
            os._exit(71)

    write = s._journal_write
    def journal(name, *args, **kwargs):
        result = write(name, *args, **kwargs)
        if result:
            stop(name)
        return result
    s._journal_write = journal
    revoke = s._revoke_firefox_locked
    def revoked():
        revoke()
        if (root / 'applying.bin').exists():
            stop('revoked')
    s._revoke_firefox_locked = revoked
    load = core_api.CoreAPI.load_config
    calls = []
    def loaded(*args, **kwargs):
        result = load(*args, **kwargs)
        calls.append(1)
        stop('deny-loaded' if len(calls) == 1 else 'loaded')
        return result
    core_api.CoreAPI.load_config = loaded
    check = s._verify_connected
    def verified(*args, **kwargs):
        result = check(*args, **kwargs)
        stop('readback')
        return result
    s._verify_connected = verified
    try:
        s.connect(0)
    finally:
        s.close()
    raise AssertionError('crash boundary not reached')


def run(pkg):
    assert os.name == 'nt' and (pkg / 'package.json').is_file()
    with tempfile.TemporaryDirectory(prefix='RH-T11-crash-') as work:
        for phase in PHASES:
            root = Path(work) / phase
            root.mkdir()
            env = dict(os.environ, RH_STANDALONE_DATA=str(root), RH_STANDALONE_V2=str(root / 'no-v2'))
            env.pop('RH_SYSTEM_PROXY_REAL_TEST', None)
            def process(*args, commands=()):
                return subprocess.run(PY + list(args), cwd=pkg, env=env, capture_output=True,
                                      input=b''.join((json.dumps(x)+'\n').encode() for x in commands),
                                      timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
            child = process(str(Path(__file__).resolve()), str(pkg), phase)
            assert child.returncode == 71, (phase, child.returncode, child.stderr[-400:])
            assert (root / 'applying.bin').is_file()
            before = process('standalone.py', commands=[{'action': 'read'}, {'action': 'connect', 'port': 0}])
            states = [json.loads(s) for s in before.stdout.splitlines()]
            assert len(states) == 2 and all(not x['connected'] and x['recovery']['required'] for x in states), phase
            inspect = process('relay_repair.py', '--inspect')
            assert json.loads(inspect.stdout)['required'], phase
            for _ in range(2):
                repaired = process('relay_repair.py', '--restore-network', '--confirm')
                assert repaired.returncode == 0 and json.loads(repaired.stdout)['recovery_complete'], phase
            assert not (root / 'applying.bin').exists() and not list((root / 'cores').glob('rh-core-*')), phase
            restart = process('standalone.py', commands=[
                {'action': 'import', 'source': str(root / 'fixture.yaml')},
                {'action': 'connect', 'port': 0}, {'action': 'disconnect'}])
            replies = [json.loads(s) for s in restart.stdout.splitlines()]
            assert len(replies) == 3 and replies[1]['connected'] and not replies[2]['connected'], phase
            print(phase, 'restart blocked, repair x2, reconnect OK', flush=True)


if __name__ == '__main__':
    package = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) == 3 and sys.argv[2] in PHASES:
        crash(package, Path(os.environ['RH_STANDALONE_DATA']), sys.argv[2])
    else:
        run(package)
