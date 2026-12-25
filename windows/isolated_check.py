"""Offline package self-check for a copy extracted outside the source repo.

Runs only with the package's own modules and candidate core. Uses temporary
directories, loopback only, no system proxy takeover and no downloads.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import socketserver
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(work_dir):
    import standalone
    import https_trust
    import migration
    import recovery
    import firefox_binding
    import residential_policy
    import relay_repair
    assert Path(standalone.__file__).resolve().parent == HERE, 'module path escaped package'
    manifest = json.loads((HERE / 'package.json').read_text(encoding='utf-8-sig'))
    if manifest.get('version') != '1.1.1':
        raise RuntimeError('expected 1.1.1')
    if not https_trust.BUNDLED_ROOTS:
        raise RuntimeError('bundled public roots missing or corrupt')
    core = HERE / 'mihomo' / 'mihomo-windows-amd64-v1.exe'
    if sha(core) != standalone.CORE_SHA256:
        raise RuntimeError('packaged core hash mismatch')
    root = Path(work_dir)
    root.mkdir(parents=True, exist_ok=True)
    # 1) Normal standalone protocol/session: import, connect, mode switch, reconnect.
    yaml = root / 'fixture.yaml'
    yaml.write_text(
        'proxies:\n'
        '- {name: A, type: http, server: 127.0.0.1, port: 39002}\n'
        'proxy-groups:\n'
        '- {name: 手动组, type: select, proxies: [A]}\n'
        'rules:\n- MATCH,手动组\n', encoding='utf-8')
    data = root / 'v3-normal'
    s = standalone.StandaloneSession(core, standalone.CORE_SHA256,
                                     standalone.CORE_VERSION, data_root=data)
    try:
        state = s.import_local(yaml)
        if state.get('status') != 'imported':
            raise RuntimeError('import failed: ' + str(state.get('error')))
        state = s.connect(0)
        if not state.get('connected'):
            raise RuntimeError('connect failed: ' + str(state.get('error')))
        if state.get('betaVersion') != manifest['version']:
            raise RuntimeError('runtime and manifest versions differ')
        # Local-only mode switch and reconnect.
        if s.set_front('A')['error']:
            raise RuntimeError('set_front failed')
        state = s.set_mode('global')
        if state.get('error'):
            raise RuntimeError('mode switch failed: ' + state['error'])
        state = s.disconnect()
        if state.get('connected'):
            raise RuntimeError('disconnect failed')
        state = s.connect(0)
        if not state.get('connected'):
            raise RuntimeError('reconnect failed: ' + str(state.get('error')))
    finally:
        s.close()
    # 2) Simulated crash journal + independent repair recovery.
    journal_source = data / 'applying.bin'
    s = standalone.StandaloneSession(core, standalone.CORE_SHA256,
                                     standalone.CORE_VERSION, data_root=data)
    try:
        s.import_local(yaml)
        s.connect(0)
        journal_bytes = journal_source.read_bytes()
        s.disconnect()
    finally:
        s.close()
    journal_source.write_bytes(journal_bytes)
    s = standalone.StandaloneSession(core, standalone.CORE_SHA256,
                                     standalone.CORE_VERSION, data_root=data)
    try:
        crashed = s.state()
        if not crashed['recovery']['required'] or crashed['connected']:
            raise RuntimeError('crash journal not detected')
        repaired = s.repair_recovery('restore_network', confirm=True)
        if repaired.get('error') or repaired['recovery']['required']:
            raise RuntimeError('recovery repair failed: ' + str(repaired.get('error')))
        s.import_local(yaml)
        if not s.connect(0).get('connected'):
            raise RuntimeError('connect after repair failed')
        s.disconnect()
    finally:
        s.close()
    # 3) v2 DPAPI preview/migration/rollback with a temporary Firefox profile.
    v2 = root / 'v2'
    v3 = root / 'v3-migrated'
    v2.mkdir()
    profile = root / 'ff-profile'
    profile.mkdir()
    (profile / 'prefs.js').write_bytes(b'user_pref("network.proxy.type", 0);\n')
    dummy = root / 'firefox.exe'
    dummy.write_bytes(b'fixture')
    orig = root / 'Orig.exe'
    orig.write_bytes(b'fixture')
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(('127.0.0.1', 0))
    ff_port = probe.getsockname()[1]
    probe.close()
    record_obj = {'directory': str(profile.resolve()), 'port': ff_port,
                  'identity': [], 'original': {}, 'created': True,
                  'separator': False}
    with firefox_binding.change(record_obj, True):
        pass
    user_before = (profile / 'user.js').read_bytes()
    state = {
        'version': 1, 'rev': 1,
        'profile': {'type': 'http', 'server': '127.0.0.1', 'port': 39005,
                    'username': 'u', 'password': 'FAKE-ISOLATED-PASSWORD'},
        'apps': [{'path': str(orig), 'policy': 'original'},
                 {'path': str(dummy), 'policy': 'residential', 'adapter': 'firefox',
                  'directory': str(profile.resolve())}],
        'mode': 'rule', 'enabled': False,
        'firefox': record_obj,
    }
    (v2 / 'state.bin').write_bytes(standalone.dpapi_protect(
        json.dumps(state, ensure_ascii=False).encode('utf-8'), False))
    before = {p.name: sha(p) for p in v2.iterdir() if p.is_file()}
    preview = migration.preview(v2, v3, standalone.dpapi_protect)
    if not preview.get('ok'):
        raise RuntimeError('migration preview failed: ' + str(preview.get('blockers')))
    migrated = migration.apply_migration(v2, v3, standalone.dpapi_protect,
                                         confirm=True, expected_plan=preview['plan_id'])
    if not migrated.get('ok'):
        raise RuntimeError('migration failed')
    if (profile / 'user.js').read_bytes() != user_before:
        raise RuntimeError('Firefox marker was changed or duplicated')
    if {p.name: sha(p) for p in v2.iterdir() if p.is_file()} != before:
        raise RuntimeError('v2 data changed')
    cfg = residential_policy.ResidentialStore(
        v3 / 'residential.bin', standalone.dpapi_protect).load()
    if not cfg.get('firefox') or cfg.get('profile', {}).get('password') != 'FAKE-ISOLATED-PASSWORD':
        raise RuntimeError('migrated fields not encrypted/readable')
    rolled = migration.rollback_migration(v2, v3, standalone.dpapi_protect, confirm=True)
    if not rolled.get('ok'):
        raise RuntimeError('rollback failed')
    if {p.name: sha(p) for p in v2.iterdir() if p.is_file()} != before:
        raise RuntimeError('v2 data changed by rollback')
    # 4) Independent repair CLI inspect path.
    status = relay_repair.run_action(data, 'inspect',
                                     protector=standalone.dpapi_protect)
    return {
        'package': HERE.name,
        'version': manifest['version'],
        'module_in_package': True,
        'core_sha256': standalone.CORE_SHA256,
        'import_connect_switch_reconnect_exit': True,
        'crash_repair_restart': True,
        'migration_preview_dpapi_rollback': True,
        'firefox_marker_single': True,
        'v2_preserved': True,
        'repair_inspect_required': bool(status.get('required')),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--work-dir', required=True)
    args = parser.parse_args(argv)
    result = run(args.work_dir)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
