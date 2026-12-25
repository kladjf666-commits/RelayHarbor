"""T11 migration, crash recovery, repair entry and 1.2.2 package tests."""
import copy
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'windows'), str(ROOT / 'shared'), str(ROOT / 'tests')]
import firefox_binding
import migration
import recovery
import relay_repair
import residential_policy
import standalone
import system_proxy
import test_standalone as t05
import test_t06 as t06
import test_t07 as t07
from test_t09 import FAKE_PASSWORD, fixture_doc, record
from test_t10 import T10Fixture, T10Core

cipher = t06.cipher
V2_PASSWORD = 'FAKE-T11-V2-RESIDENTIAL-PASSWORD-9K3'


def hashes(root):
    root = Path(root)
    result = {}
    if not root.is_dir():
        return result
    for path in sorted(p for p in root.rglob('*') if p.is_file()):
        result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


class T11MigrationFixture(T10Fixture):
    def assert_only_session_logs(self):
        self.assertEqual([p.name for p in self.v3.iterdir()], ['diagnostics'])
        for path in (self.v3 / 'diagnostics').iterdir():
            self.assertRegex(path.name, r'^trace-\d{20}-[0-9a-f]{12}\.jsonl$')
            self.assertTrue(path.is_file())

    def setUp(self):
        super().setUp()
        self.base = self.dir / 'migrate-case'
        self.v2 = self.base / 'v2'
        self.v3 = self.base / 'v3'
        self.verge = self.base / 'verge'
        self.valid_paths.update({
            'C:\\Apps\\Orig.exe', 'C:\\Apps\\Res.exe', self.ff_path})
        self.v2.mkdir(parents=True)
        # Existing legacy Firefox managed block (must be adopted, not duplicated).
        self.v2_firefox = {
            'directory': str(self.ff_profile.resolve()), 'port': 23456,
            'identity': [], 'original': {}, 'created': False, 'separator': False,
        }
        with firefox_binding.change(self.v2_firefox, True):
            pass
        self.v2_user_js = (self.ff_profile / 'user.js').read_bytes()
        self.v2_state = {
            'version': 1, 'rev': 5,
            'profile': {'type': 'http', 'server': '127.0.0.1', 'port': 39005,
                        'username': 'olduser', 'password': V2_PASSWORD},
            'apps': [
                {'path': 'C:\\Apps\\Orig.exe', 'policy': 'original'},
                {'path': 'C:\\Apps\\Res.exe', 'policy': 'residential', 'adapter': 'process'},
                {'path': self.ff_path, 'policy': 'residential', 'adapter': 'firefox',
                 'directory': str(self.ff_profile.resolve())},
            ],
            'mode': 'global', 'enabled': True, 'source': 'legacy-default',
            'firefox': copy.deepcopy(self.v2_firefox),
        }
        (self.v2 / 'state.bin').write_bytes(
            cipher(json.dumps(self.v2_state, ensure_ascii=False).encode('utf-8'), False))
        (self.v2 / 'legacy-note.txt').write_bytes(b'v2-untouched-fixture')
        (self.verge / 'profiles').mkdir(parents=True)
        (self.verge / 'profiles' / 'Script.js').write_text(
            '// RelayHarbor deny BEGIN\n// RelayHarbor deny END\n', encoding='utf-8')
        (self.verge / 'clash-verge.yaml').write_text(
            'rules:\n  - SUB-RULE,(PROCESS-PATH,C:\\Legacy.exe),RH_Only_Deny\n', encoding='utf-8')

    def new_session(self, *, v3=None, v2=None, verge=None):
        data = v3 or self.v3
        s = standalone.StandaloneSession(
            self.dir / 'pkg' / 'mihomo' / 'mihomo.exe', 'a' * 64, 'v1.19.35',
            data_root=data, v2_root=v2 or self.v2,
            legacy_verge=verge if verge is not None else self.verge,
            host_factory=self.core.host_factory, api_factory=self.core.api_factory,
            protector=cipher, fetcher=t06.NoNetworkFetcher(),
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths})
        self.addCleanup(s.close)
        return s


class MigrationTests(T11MigrationFixture):
    def test_interrupted_or_concurrent_external_edit_is_preserved(self):
        def edit(where):
            if where == 'after_residential':
                (self.v3 / 'subscriptions.bin').write_bytes(b'external')
        with self.assertRaises(migration.MigrationError):
            migration.apply_migration(
                self.v2, self.v3, cipher, confirm=True, legacy_verge=self.verge,
                path_validator=lambda p: True, _fault=edit)
        self.assertEqual((self.v3 / 'subscriptions.bin').read_bytes(), b'external')
        with self.assertRaises(migration.MigrationError):
            migration.rollback_migration(self.v2, self.v3, cipher, confirm=True)
        self.assertEqual((self.v3 / 'subscriptions.bin').read_bytes(), b'external')

    def test_rollback_refuses_changed_legacy_data(self):
        migration.apply_migration(self.v2, self.v3, cipher, confirm=True,
                                  legacy_verge=self.verge, path_validator=lambda p: True)
        before = hashes(self.v3)
        (self.v2 / 'state.bin').write_bytes(b'changed')
        with self.assertRaises(migration.MigrationError):
            migration.rollback_migration(self.v2, self.v3, cipher, confirm=True)
        self.assertEqual(hashes(self.v3), before)

    def test_preview_is_read_only_and_has_no_password(self):
        before = hashes(self.v2)
        preview = migration.preview(
            self.v2, self.v3, cipher,
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths},
            legacy_verge=self.verge)
        self.assertTrue(preview['ok'], preview['blockers'])
        self.assertEqual(preview['target']['residential'],
                         {'enabled': True, 'mode': 'global'})
        self.assertEqual(preview['target']['normal_mode'], 'rule')
        self.assertEqual(preview['target']['apps_count'], 3)
        self.assertTrue(preview['target']['profile']['hasPassword'])
        self.assertTrue(preview['target']['firefox']['bound'])
        self.assertEqual(preview['target']['firefox']['restore'], 'adopt_existing_marker')
        self.assertTrue(preview['legacy_deny']['detected'])
        self.assertIn('Script.js', preview['legacy_deny']['files'])
        self.assertNotIn(V2_PASSWORD, json.dumps(preview, ensure_ascii=False))
        self.assertFalse(self.v3.exists(), 'preview must not create v3')
        self.assertEqual(hashes(self.v2), before)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        # Session boot provides the same read-only preview in state.
        s = self.new_session()
        state = s.state()
        self.assertTrue(state['migration']['available'])
        self.assertTrue(state['migration']['ok'])
        self.assertNotIn(V2_PASSWORD, json.dumps(state, ensure_ascii=False))
        record('T11-A-preview.json', {
            'read_only_preview': True, 'password_absent': True,
            'apps_previewed': 3, 'firefox_binding_previewed': True,
            'legacy_deny_detected': True, 'v2_hashes_unchanged': True})

    def test_confirmed_migration_fields_idempotency_and_v2_preservation(self):
        before = hashes(self.v2)
        s = self.new_session()
        self.assertIn('迁移', s.state()['notice'] + s.state()['error'] + json.dumps(s.state()['migration'], ensure_ascii=False))
        # Explicit confirmation is required.
        state = s.migration_apply(confirm=False)
        self.assertNotEqual(state['error'], '')
        self.assert_only_session_logs()
        state = s.migration_preview()
        self.assertTrue(state['migration']['can_apply'])
        state = s.migration_apply(confirm=True)
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'idle')
        self.assertFalse(state['systemProxy']['applied'])
        self.assertTrue(state['residential']['configured'])
        self.assertTrue(state['residential']['enabled'])
        self.assertEqual(state['residential']['mode'], 'global')
        self.assertEqual(s.mode, 'rule')
        self.assertEqual(len(s.residential_config['apps']), 3)
        self.assertEqual(s.residential_config['profile']['password'], V2_PASSWORD)
        self.assertTrue(s.residential_config['firefox']['path'].casefold()
                        == self.ff_path.casefold())
        self.assertEqual(s.residential_config['firefox']['port'], 23456)
        self.assertEqual(s.state()['firefox']['status'], 'saved')
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes().count(firefox_binding.START), 1)
        self.assertEqual(hashes(self.v2), before)
        self.assertNotIn(V2_PASSWORD.encode(), (self.v3 / 'residential.bin').read_bytes())
        self.assertNotIn(V2_PASSWORD, json.dumps(state, ensure_ascii=False))
        marker = migration.migration_status(self.v3, cipher)
        self.assertEqual(marker['status'], 'complete')
        self.assertTrue(marker['files_match'])
        # Idempotent repeat does not rewrite files or duplicate markers.
        v3_before = hashes(self.v3)
        state2 = s.migration_apply(confirm=True)
        self.assertEqual(state2.get('error', ''), '', state2.get('error'))
        self.assertIn('未重复', state2['notice'])
        self.assertEqual(hashes(self.v3), v3_before)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        s.close()
        # Fresh process sees already migrated and does not duplicate anything.
        s2 = self.new_session()
        st2 = s2.state()
        self.assertTrue(st2['migration']['already_migrated'])
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        self.assertEqual(hashes(self.v2), before)
        record('T11-A-migration.json', {
            'confirm_required': True, 'default_disconnected': True,
            'system_proxy_untouched': True, 'profile_restored_encrypted': True,
            'apps_migrated': 3, 'firefox_adopted_single_marker': True,
            'v2_hashes_unchanged': True, 'idempotent_repeat': True,
            'fresh_session_already_migrated': True})

    def test_blockers_corrupt_other_account_v3_conflict_and_firefox_checks(self):
        before = hashes(self.v2)
        # Wrong-account protector cannot decrypt old state.
        wrong = lambda data, decrypt=False: b'wrong' if decrypt else b'x' + bytes(data)
        bad = migration.preview(self.v2, self.v3, wrong, legacy_verge=self.verge)
        self.assertFalse(bad['ok'])
        self.assertTrue(any('解密' in b or '账户' in b for b in bad['blockers']))
        # Existing v3 data blocks migration and remains untouched.
        self.v3.mkdir(parents=True)
        (self.v3 / 'existing.bin').write_bytes(b'keep')
        blocked = migration.preview(
            self.v2, self.v3, cipher,
            path_validator=lambda p: True, legacy_verge=self.verge)
        self.assertFalse(blocked['ok'])
        self.assertTrue(any('v3 已有' in b for b in blocked['blockers']))
        (self.v3 / 'existing.bin').unlink()
        self.v3.rmdir()
        # Firefox profile occupied during commit.
        self.locked_profiles.add(str(self.ff_profile.resolve()).casefold())
        s = self.new_session()
        state = s.migration_apply(confirm=True)
        self.assertNotEqual(state['error'], '')
        self.assertIn('退出', state['error'])
        self.assert_only_session_logs()
        self.assertEqual(hashes(self.v2), before)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        self.locked_profiles.discard(str(self.ff_profile.resolve()).casefold())
        # Tampered Firefox marker must block, not append a second block.
        tampered = self.v2_user_js + b'// external\n'
        (self.ff_profile / 'user.js').write_bytes(tampered)
        bad_ff = migration.preview(
            self.v2, self.v3, cipher,
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths})
        self.assertFalse(bad_ff['ok'])
        self.assertTrue(any('Firefox' in b for b in bad_ff['blockers']))
        (self.ff_profile / 'user.js').write_bytes(self.v2_user_js)
        # Legacy applying marker and corrupt state.
        (self.v2 / 'applying').write_bytes(b'5')
        blocked = migration.preview(
            self.v2, self.v3, cipher,
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths})
        self.assertFalse(blocked['ok'])
        self.assertTrue(any('applying' in b for b in blocked['blockers']))
        (self.v2 / 'applying').unlink()
        (self.v2 / 'state.bin').write_bytes(b'corrupt-state')
        corrupt = migration.preview(self.v2, self.v3, cipher, path_validator=lambda p: True)
        self.assertFalse(corrupt['ok'])
        self.assertEqual((self.v2 / 'state.bin').read_bytes(), b'corrupt-state')
        record('T11-A-blockers.json', {
            'wrong_account_rejected': True, 'v3_conflict_not_overwritten': True,
            'firefox_occupied_rejected': True, 'firefox_tamper_not_duplicated': True,
            'legacy_applying_blocked': True, 'corrupt_v2_preserved': True})

    def test_interrupted_migration_resume_and_fault_rollback(self):
        before = hashes(self.v2)
        class Interrupt(BaseException):
            pass
        def crash(stage):
            if stage == 'after_residential':
                raise Interrupt()
        with self.assertRaises(Interrupt):
            migration.apply_migration(
                self.v2, self.v3, cipher, confirm=True,
                path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths},
                legacy_verge=self.verge, _fault=crash)
        self.assertTrue((self.v3 / 'migration.bin').is_file())
        marker = migration._load_marker(self.v3, cipher)
        self.assertEqual(marker['status'], 'applying')
        self.assertTrue((self.v3 / 'residential.bin').is_file())
        self.assertEqual(hashes(self.v2), before)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        # Resume completes safely from the matching interrupted marker.
        result = migration.apply_migration(
            self.v2, self.v3, cipher, confirm=True,
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths},
            legacy_verge=self.verge)
        self.assertTrue(result['ok'])
        self.assertFalse(result['already_migrated'])
        self.assertEqual(migration.migration_status(self.v3, cipher)['status'], 'complete')
        self.assertEqual(hashes(self.v2), before)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), self.v2_user_js)
        # Ordinary caught faults clean up all partial v3 files.
        for stage in ('before_stage', 'after_stage', 'after_marker',
                      'after_residential', 'after_subscriptions', 'after_complete'):
            data = self.base / ('fault-v3-' + stage)
            def fail(where, expected=stage):
                if where == expected:
                    raise OSError('simulated disk error')
            with self.assertRaises(OSError):
                migration.apply_migration(
                    self.v2, data, cipher, confirm=True,
                    path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths},
                    legacy_verge=self.verge, _fault=fail)
            self.assertFalse((data / 'residential.bin').exists())
            self.assertFalse((data / 'subscriptions.bin').exists())
            self.assertFalse((data / 'migration.bin').exists())
            self.assertEqual(hashes(self.v2), before)
        record('T11-A-interrupt.json', {
            'resume_after_interrupted_marker': True, 'fault_stages_rolled_back': 6,
            'v2_hashes_unchanged': True, 'firefox_marker_not_duplicated': True})

    def test_session_protocol_migration_actions(self):
        s = self.new_session()
        state = s.handle({'action': 'migration_preview'})
        self.assertTrue(state['migration']['ok'])
        self.assertTrue(state['migration']['can_apply'])
        state = s.handle({'action': 'migration_apply', 'confirm': False})
        self.assertNotEqual(state['error'], '')
        state = s.handle({'action': 'migration_apply', 'confirm': True,
                          'plan_id': state['migration']['plan_id']})
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertTrue(state['migration']['already_migrated'])
        state = s.handle({'action': 'migration_rollback', 'confirm': True})
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertEqual(state['migration']['status'], 'none')
        # Migration actions are blocked while connected.
        s.import_local(self.yaml)
        self.assertTrue(s.connect(0)['connected'])
        state = s.handle({'action': 'migration_apply', 'confirm': True})
        self.assertNotEqual(state['error'], '')
        s.disconnect()
        record('T11-A-protocol-actions.json', {
            'preview': True, 'apply_confirm_gate': True,
            'apply_with_plan': True, 'rollback': True,
            'blocked_while_connected': True})

    def test_occupied_legacy_firefox_port_blocks_migration(self):
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Recreate the legacy record/user.js with an occupied port.
        (self.ff_profile / 'user.js').unlink()
        self.v2_firefox['port'] = 0
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(('127.0.0.1', 0))
        occupied_port = probe.getsockname()[1]
        probe.close()
        holder.bind(('127.0.0.1', occupied_port))
        holder.listen(1)
        try:
            self.v2_firefox['port'] = occupied_port
            with firefox_binding.change(self.v2_firefox, True):
                pass
            self.v2_firefox = copy.deepcopy(self.v2_firefox)
            state = copy.deepcopy(self.v2_state)
            state['firefox'] = copy.deepcopy(self.v2_firefox)
            state['apps'][2]['directory'] = str(self.ff_profile.resolve())
            (self.v2 / 'state.bin').write_bytes(
                cipher(json.dumps(state, ensure_ascii=False).encode('utf-8'), False))
            before = hashes(self.v2)
            s = self.new_session()
            result = s.migration_apply(confirm=True)
            self.assertNotEqual(result['error'], '')
            self.assertIn('端口', result['error'])
            self.assert_only_session_logs()
            self.assertEqual(hashes(self.v2), before)
        finally:
            holder.close()
        record('T11-A-port-conflict.json', {
            'occupied_firefox_port_blocked': True, 'v2_unchanged': True,
            'v3_configuration_not_created': True})

    def test_migration_preserves_logs_but_rejects_unknown_files(self):
        folder = self.v3 / 'diagnostics'
        folder.mkdir(parents=True)
        trace = folder / 'trace-20261225000000000000-abcdef012345.jsonl'
        trace.write_bytes(b'{}\n')
        other = folder / 'other.bin'
        other.write_bytes(b'keep')
        with self.assertRaises(migration.MigrationError):
            migration.apply_migration(self.v2, self.v3, cipher, confirm=True,
                                      path_validator=lambda p: True)
        self.assertEqual(other.read_bytes(), b'keep')
        other.unlink()
        migration.apply_migration(self.v2, self.v3, cipher, confirm=True,
                                  path_validator=lambda p: True)
        migration.rollback_migration(self.v2, self.v3, cipher, confirm=True)
        self.assertEqual(trace.read_bytes(), b'{}\n')

    def test_session_unbind_rollback_to_v2_and_rollback_refusal(self):
        before = hashes(self.v2)
        s = self.new_session()
        state = s.migration_apply(confirm=True)
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        # Unbind in v3 restores the selected profile and leaves v2 files intact.
        state = s.save_app(self.ff_path, 'default')
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertFalse(state['firefox']['bound'])
        self.assertFalse((self.ff_profile / 'user.js').exists())
        self.assertEqual((self.ff_profile / 'prefs.js').read_bytes(), self.ff_prefs_original)
        self.assertEqual(hashes(self.v2), before)
        # Because v3 changed after migration, automatic rollback refuses.
        state = s.migration_rollback(confirm=True)
        self.assertNotEqual(state['error'], '')
        self.assertTrue((self.v3 / 'residential.bin').is_file())
        # Separate untouched migration can roll back to the legacy layout.
        base2 = self.dir / 'rollback-case'
        v2b, v3b, vergeb = base2 / 'v2', base2 / 'v3', base2 / 'verge'
        v2b.mkdir(parents=True)
        # Restore profile marker for the fresh v2 fixture.
        (self.ff_profile / 'user.js').write_bytes(self.v2_user_js)
        (v2b / 'state.bin').write_bytes((self.v2 / 'state.bin').read_bytes())
        before_b = hashes(v2b)
        result = migration.apply_migration(
            v2b, v3b, cipher, confirm=True,
            path_validator=lambda p: p.casefold() in {v.casefold() for v in self.valid_paths})
        self.assertTrue(result['ok'])
        state_before = (self.ff_profile / 'user.js').read_bytes()
        rb = migration.rollback_migration(v2b, v3b, cipher, confirm=True)
        self.assertTrue(rb['ok'])
        self.assertFalse((v3b / 'residential.bin').exists())
        self.assertFalse((v3b / 'subscriptions.bin').exists())
        self.assertFalse((v3b / 'migration.bin').exists())
        self.assertEqual(hashes(v2b), before_b)
        self.assertEqual((self.ff_profile / 'user.js').read_bytes(), state_before)
        # Legacy v2 state still decrypts and its single Firefox marker matches.
        legacy = json.loads(cipher((v2b / 'state.bin').read_bytes(), True).decode('utf-8'))
        self.assertEqual(legacy['version'], 1)
        self.assertEqual(legacy['mode'], 'global')
        self.assertEqual(len(legacy['apps']), 3)
        self.assertTrue(firefox_binding.matches(legacy['firefox']))
        record('T11-A-rollback.json', {
            'v3_unbind_restores_profile': True, 'v2_hashes_unchanged_by_unbind': True,
            'rollback_refused_after_v3_change': True,
            'clean_rollback_removes_v3_migration_files': True,
            'legacy_v2_readable_after_rollback': True})


class RecoveryJournalTests(T10Fixture):
    def test_connect_apply_journal_and_clean_disconnect_clear(self):
        data = self.dir / 'journal-clean'
        s = self.prepared(data=data)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        journal = recovery.load_journal(data, cipher)
        self.assertIsNotNone(journal)
        self.assertEqual(journal['phase'], 'connected')
        self.assertEqual(journal['host']['pid'], state['pid'])
        self.assertNotIn('control_secret', json.dumps(journal))
        # Live policy change writes applying during the transaction.
        s.set_front('A')
        state = s.set_mode('global')
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        journal = recovery.load_journal(data, cipher)
        self.assertEqual(journal['phase'], 'connected')
        state = s.disconnect()
        self.assertFalse(state['connected'])
        self.assertIsNone(recovery.load_journal(data, cipher))
        record('T11-B-journal-lifecycle.json', {
            'journal_written_on_connect': True, 'phase_connected': True,
            'cleared_on_clean_disconnect': True})

    def test_boot_pending_journal_blocks_mutation_and_restore_recovers(self):
        data = self.dir / 'journal-crash'
        s = self.prepared(data=data)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        journal = recovery.load_journal(data, cipher)
        journal['phase'] = 'applying'
        journal['operation'] = 'policy'
        s.disconnect()
        s.close()
        # Simulate backend/UI killed while an applying journal stayed on disk.
        recovery.write_journal(data, cipher, journal)
        s2 = self.session(data=data)
        state = s2.state()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertTrue(state['recovery']['required'])
        self.assertTrue(state['recovery']['mutationBlocked'])
        self.assertEqual(state['recovery']['journal']['phase'], 'applying')
        blocked = s2.connect(0)
        self.assertFalse(blocked['connected'])
        self.assertNotEqual(s2.save_residential(self.profile())['error'], '')
        refused = s2.repair_recovery('restore_network', confirm=False)
        self.assertNotEqual(refused['error'], '')
        state = s2.repair_recovery('restore_network', confirm=True)
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertFalse(state['recovery']['required'])
        self.assertTrue(state['recovery']['last']['recovery_complete'])
        self.assertIsNone(recovery.load_journal(data, cipher))
        self.assertFalse(state['connected'])
        self.assertEqual(s2.import_local(self.yaml)['status'], 'imported')
        state = s2.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        s2.disconnect()
        s2.close()
        record('T11-B-F07-interrupted-journal.json', {
            'restart_not_reusing_success': True, 'mutation_blocked': True,
            'restore_network_required_confirm': True, 'journal_cleared': True,
            'connect_after_repair': True})

    def test_corrupt_journal_preserved_and_archived_by_restore(self):
        data = self.dir / 'journal-corrupt'
        data.mkdir(parents=True)
        corrupt = b'not-a-protected-journal'
        (data / 'applying.bin').write_bytes(corrupt)
        s = self.session(data=data)
        state = s.state()
        self.assertTrue(state['recovery']['required'])
        self.assertTrue(state['recovery']['journalPresent'])
        self.assertIn('损坏', state['recovery']['journalError'])
        self.assertNotEqual(s.save_residential(self.profile())['error'], '')
        state = s.repair_recovery('restore_network', confirm=True)
        self.assertFalse(state['recovery']['required'])
        archived = list(data.glob('applying.corrupt.*.bin'))
        self.assertEqual(len(archived), 1)
        self.assertEqual(archived[0].read_bytes(), corrupt)
        self.assertFalse((data / 'applying.bin').exists())
        record('T11-B-corrupt-journal.json', {
            'corrupt_record_preserved': True, 'archived_not_silently_deleted': True,
            'mutation_blocked_before_repair': True})

    def test_core_exit_does_not_reuse_old_success(self):
        data = self.dir / 'core-exit'
        s = self.prepared(data=data)
        state = s.connect(0)
        self.assertTrue(state['connected'], state.get('error'))
        host = s.host
        host.crash(9)
        state = s.read()
        self.assertFalse(state['connected'])
        self.assertEqual(state['status'], 'error')
        self.assertIn('退出码 9', state['error'])
        self.assertIsNone(recovery.load_journal(data, cipher))
        state = s.disconnect()
        self.assertFalse(state['connected'])
        record('T11-B-F07-core-exit.json', {
            'core_exit_detected': True, 'old_success_not_kept': True,
            'journal_not_left_after_in_process_recovery': True})

    def test_firefox_external_edit_during_journal_boot_does_not_claim_protected(self):
        data = self.dir / 'ff-crash'
        s = self.ff_session(name='ff-crash', connected=True, enabled=True, mode='rule')
        # ff_session uses data_root=self.dir/'ff-crash'; correlate paths
        journal_bytes = (data / 'applying.bin').read_bytes()
        s.disconnect()
        s.close()
        (self.ff_profile / 'user.js').write_bytes(
            (self.ff_profile / 'user.js').read_bytes() + b'// external-after-crash\n')
        (data / 'applying.bin').write_bytes(journal_bytes)
        s2 = self.session(data=data)
        state = s2.state()
        self.assertTrue(state['recovery']['required'])
        self.assertFalse(state['firefox']['verified'])
        self.assertNotEqual(state['firefox']['status'], 'loaded')
        self.assertEqual((self.ff_profile / 'user.js').read_bytes().count(b'external-after-crash'), 1)
        s2.repair_recovery('restore_network', confirm=True)
        record('T11-B-F07-firefox-journal.json', {
            'firefox_not_verified_after_crash': True, 'external_edit_preserved': True})


class ProxyRecoveryTests(t07.T07Fixture):
    def test_restore_owned_proxy_and_preserve_external_edit(self):
        original = t07.initial_states()['manual']
        adapter = t07.FakeSystemProxy(original)
        s, core, adapter = self.make(adapter=adapter)
        s.import_local(self.yaml)
        state = s.connect(0, takeover='system')
        self.assertTrue(state['systemProxy']['confirmRequired'])
        state = s.proxy_confirm()
        self.assertTrue(state['systemProxy']['applied'], state.get('error'))
        record_bytes = (self.data / 'system_proxy.bin').read_bytes()
        planned = copy.deepcopy(adapter.state)
        journal_bytes = (self.data / 'applying.bin').read_bytes()
        s.close()
        # Simulate crash: restore protected record/journal and planned system state.
        adapter.state = copy.deepcopy(planned)
        (self.data / 'system_proxy.bin').write_bytes(record_bytes)
        (self.data / 'applying.bin').write_bytes(journal_bytes)
        proxy_ctl = system_proxy.SystemProxyController(adapter, cipher, self.data)
        result = recovery.restore_proxy_record(proxy_ctl)
        self.assertEqual(result['outcome'], 'restored', result)
        self.assertTrue(system_proxy.same_exact(adapter.state, original))
        self.assertFalse((self.data / 'system_proxy.bin').exists())
        # External edit after takeover is preserved, not overwritten.
        adapter.state = copy.deepcopy(planned)
        (self.data / 'system_proxy.bin').write_bytes(record_bytes)
        external = t07.initial_states()['pac']
        adapter.state = copy.deepcopy(external)
        result = recovery.restore_proxy_record(proxy_ctl)
        self.assertEqual(result['outcome'], 'external_preserved', result)
        self.assertTrue(system_proxy.same_exact(adapter.state, external))
        self.assertTrue((self.data / 'system_proxy.bin').is_file())
        record('T11-B-F08-proxy-recovery.json', {
            'owned_restored': True, 'external_preserved': True,
            'record_kept_for_external': True})

    def test_session_recovery_restores_proxy_and_clears_journal(self):
        original = t07.initial_states()['manual']
        adapter = t07.FakeSystemProxy(original)
        s, core, adapter = self.make(adapter=adapter)
        s.import_local(self.yaml)
        self.assertTrue(s.connect(0, takeover='system')['systemProxy']['confirmRequired'])
        self.assertTrue(s.proxy_confirm()['systemProxy']['applied'])
        record_bytes = (self.data / 'system_proxy.bin').read_bytes()
        planned = copy.deepcopy(adapter.state)
        journal_bytes = (self.data / 'applying.bin').read_bytes()
        s.close()
        adapter.state = copy.deepcopy(planned)
        (self.data / 'system_proxy.bin').write_bytes(record_bytes)
        (self.data / 'applying.bin').write_bytes(journal_bytes)
        s2, _, _ = self.make(data=self.data, adapter=adapter)
        state = s2.state()
        self.assertTrue(state['recovery']['required'])
        self.assertTrue(state['recovery']['proxyRepairRequired'])
        self.assertEqual(state['status'], 'error')
        state = s2.repair_recovery('restore_network', confirm=True)
        self.assertEqual(state.get('error', ''), '', state.get('error'))
        self.assertFalse(state['recovery']['required'])
        self.assertTrue(system_proxy.same_exact(adapter.state, original))
        self.assertFalse((self.data / 'system_proxy.bin').exists())
        self.assertIsNone(recovery.load_journal(self.data, cipher))
        record('T11-B-F07-recovery-session-proxy.json', {
            'session_restore_proxy': True, 'journal_cleared': True,
            'external_state_restored_exact': True})

    def test_continue_protection_preserves_journal_proxy_and_policy(self):
        adapter = t07.FakeSystemProxy(t07.initial_states()['manual'])
        exe = self.dir / 'protected.exe'
        exe.write_bytes(b'fixture')
        s, core, adapter = self.make(adapter=adapter)
        # Configure a saved residential app policy directly in encrypted state.
        cfg = residential_policy.empty_config()
        cfg['profile'] = {'type': 'http', 'server': '127.0.0.1', 'port': 39005,
                          'username': 'u', 'password': 'FAKE'}
        cfg['apps'] = [{'path': 'C:\\Apps\\Protected.exe', 'policy': 'residential'}]
        residential_policy.ResidentialStore(
            self.dir / 'data' / 'residential.bin', cipher).save(cfg)
        # Write a journal and an owned proxy record to simulate an interruption.
        recovery.write_journal(self.data, cipher, {
            'version': 1, 'phase': 'restoring', 'operation': 'connect',
            'host': None, 'policy': {'residentialEnabled': True},
            'error': ''})
        journal_before = (self.data / 'applying.bin').read_bytes()
        # Make an applying proxy record using FakeSystemProxy state.
        planned = system_proxy.planned_snapshot(adapter.state, 17890)
        proxy_record = {
            'version': system_proxy.RECORD_VERSION, 'adapter': 'wininet-default-lan',
            'phase': 'applying', 'instance_id': 'fixture', 'pid': 123,
            'port': 17890, 'original': copy.deepcopy(adapter.state),
            'planned': planned, 'actual': None, 'partial': False,
            'last_error': '', 'created_at': system_proxy.now_iso(),
            'updated_at': system_proxy.now_iso(),
        }
        s.proxy_ctl.save_record(proxy_record)
        adapter.state = copy.deepcopy(planned)
        record('T11-B-continue-protection.json_pre', {}) if False else None
        result = recovery.repair(self.data, cipher, s.proxy_ctl,
                                 mode='continue_protection')
        self.assertFalse(result['network_restored'])
        self.assertFalse(result['recovery_complete'])
        self.assertTrue(result['protection_preserved'], result)
        self.assertTrue((self.data / 'applying.bin').is_file())
        self.assertEqual((self.data / 'applying.bin').read_bytes(), journal_before)
        self.assertTrue((self.data / 'system_proxy.bin').is_file())
        self.assertTrue(system_proxy.same_exact(adapter.state, planned))
        self.assertIn('保留', result['message'])
        result2 = recovery.repair(self.data, cipher, s.proxy_ctl,
                                  mode='restore_network')
        self.assertTrue(result2['network_restored'])
        self.assertTrue(result2['recovery_complete'])
        self.assertFalse((self.data / 'applying.bin').exists())
        self.assertTrue(system_proxy.same_exact(adapter.state, t07.initial_states()['manual']))
        record('T11-B-continue-protection.json', {
            'continue_keeps_journal_and_proxy': True,
            'protection_config_preserved': True,
            'restore_network_then_restores': True})


class OrphanAndCliTests(unittest.TestCase):
    def test_verified_orphan_cleanup_and_unrelated_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            cores = data / 'cores'
            cores.mkdir()

            def make_instance(name_id, host_pid, pid, port):
                folder = cores / ('rh-core-' + name_id + '-fixture')
                folder.mkdir()
                cfg = folder / 'config.yaml'
                cfg.write_text('rules:\n  - MATCH,REJECT\n', encoding='utf-8')
                info = {
                    'instance_id': name_id, 'pid': pid, 'host_pid': host_pid,
                    'port': port, 'control_port': port + 1, 'directory': str(folder),
                    'config': str(cfg), 'core': str(data / 'mihomo.exe'),
                    'sha256': 'a' * 64, 'version': 'v1.19.35',
                    'architecture': 'amd64', 'running': True,
                }
                (folder / 'instance.json').write_text(
                    json.dumps(info), encoding='utf-8')
                return folder

            a = make_instance('1111111111111111', 101, 201, 31001)
            b = make_instance('2222222222222222', 102, 202, 31002)
            c = make_instance('3333333333333333', 103, 203, 31003)
            d = make_instance('4444444444444444', 104, 204, 31004)
            unknown = make_instance('6666666666666666', 106, 206, 31006)
            e = cores / 'rh-core-5555555555555555-broken'
            e.mkdir()
            (e / 'instance.json').write_text('{broken', encoding='utf-8')

            class Ops:
                def __init__(self):
                    self.alive = {201: True, 102: True, 202: True, 203: True, 204: True, 206: True}
                    self.terminated = []
                def process_alive(self, pid):
                    return pid in self.alive
                def process_image(self, pid):
                    if pid == 203:
                        return str(data / 'other.exe')
                    return str(data / 'mihomo.exe')
                def listener_pid(self, port):
                    if port == 31004:
                        return 999
                    return 201 if port == 31001 else None
                def terminate(self, pid):
                    self.terminated.append(pid)
                    self.alive.pop(pid, None)
                    return True

            ops = Ops()
            report = recovery.cleanup_owners(data, ops)
            self.assertEqual(ops.terminated, [201])
            self.assertEqual(report['stopped'], 1)
            self.assertFalse(a.exists())
            self.assertTrue(b.exists())  # host still alive
            self.assertTrue(c.exists())  # image mismatch unresolved
            self.assertTrue(d.exists())  # listener belongs to another PID
            self.assertTrue(e.exists())
            reasons = {u['directoryName']: u['reason'] for u in report['unresolved']}
            self.assertIn(unknown.name, reasons)
            self.assertTrue(unknown.exists())
            self.assertEqual(len(reasons), 4)
            public = json.dumps(report, ensure_ascii=False)
            self.assertNotIn('corePath', public)
            self.assertNotIn(str(cores), public)
            record('T11-B-F07-orphans.json', {
                'verified_orphan_stopped': True, 'host_alive_preserved': True,
                'image_mismatch_unresolved': True, 'other_pid_port_unresolved': True,
                'broken_instance_unresolved': True, 'terminated_pids': ops.terminated,
                'no_process_name_kill': True})

    def test_independent_repair_cli_inspect_and_confirm(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / 'data'
            data.mkdir()
            protected = standalone.StandaloneSession(
                Path(temp) / 'core.exe', 'a' * 64, 'v1.19.35', data_root=data,
                protector=cipher, fetcher=t06.NoNetworkFetcher())
            protected.close()
            # Use module function with fake protector/adapter for deterministic CLI logic.
            result = relay_repair.run_action(
                data, 'inspect', protector=cipher)
            self.assertIn('required', result)
            self.assertIn('options', result)
            with self.assertRaises(recovery.RecoveryError):
                relay_repair.run_action(data, 'restore_network', confirm=False,
                                        protector=cipher)
            # Default data root env resolution.
            old = os.environ.get('RH_STANDALONE_DATA')
            try:
                os.environ['RH_STANDALONE_DATA'] = str(data)
                self.assertEqual(relay_repair.data_root_default(), data)
            finally:
                if old is None:
                    os.environ.pop('RH_STANDALONE_DATA', None)
                else:
                    os.environ['RH_STANDALONE_DATA'] = old
            record('T11-B-repair-cli.json', {
                'inspect_read_only': True, 'restore_requires_confirm': True,
                'env_data_root_supported': True})


    def test_independent_repair_cli_subprocess_json(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / 'data'
            data.mkdir()
            env = dict(os.environ, RH_STANDALONE_DATA=str(data), PYTHONPATH=str(ROOT / 'shared'))
            script = ROOT / 'windows' / 'relay_repair.py'
            run = subprocess.run([sys.executable, '-B', '-S', '-X', 'utf8',
                                  str(script), '--inspect'], env=env,
                                 capture_output=True, timeout=20)
            self.assertEqual(run.returncode, 0, run.stderr[-1000:])
            report = json.loads(run.stdout.decode('utf-8'))
            self.assertIn('required', report)
            self.assertFalse(report['required'])
            # restore-network without --confirm is refused with exit 2.
            run2 = subprocess.run([sys.executable, '-B', '-S', '-X', 'utf8',
                                   str(script), '--restore-network'], env=env,
                                  capture_output=True, timeout=20)
            self.assertEqual(run2.returncode, 2)
            # With --confirm and no repair needed, it completes with JSON exit 0.
            run3 = subprocess.run([sys.executable, '-B', '-S', '-X', 'utf8',
                                   str(script), '--restore-network', '--confirm'], env=env,
                                  capture_output=True, timeout=20)
            self.assertEqual(run3.returncode, 0, run3.stderr[-1000:])
            result = json.loads(run3.stdout.decode('utf-8'))
            self.assertTrue(result['recovery_complete'])
            self.assertNotIn(str(data), run3.stdout.decode('utf-8'))
            record('T11-B-repair-cli-subprocess.json', {
                'inspect_json': True, 'restore_confirm_enforced': True,
                'restore_json_exit0': True, 'no_path_leak': True})


class WindowsT11Tests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and t05.PACKAGE.is_dir()
                         and (t05.PACKAGE / 'package.json').is_file()
                         and (t05.PACKAGE / 'mihomo' / 'mihomo-windows-amd64-v1.exe').is_file(),
                         'T11 1.2.2 Windows package required')
    def test_windows_packaged_manifest_outside_repo_and_protocol(self):
        import hashlib
        import shutil
        package = t05.PACKAGE.resolve()
        manifest = json.loads((package / 'package.json').read_text(encoding='utf-8-sig'))
        self.assertEqual(manifest['name'], 'RelayHarbor')
        version = '1.2.2'
        self.assertEqual(manifest['version'], version)
        core = manifest['core']
        self.assertEqual(core['version'], 'v1.19.35')
        self.assertEqual(core['architecture'], 'amd64')
        self.assertEqual(core['sha256'], t05.CANDIDATE_SHA256)
        self.assertEqual(manifest['yaml']['version'], '6.0.3')
        self.assertFalse(manifest['yaml']['libyaml'])
        self.assertFalse((package / 'python.path').exists(),
                         'release package must not embed a developer path')
        manifest_text = (package / 'package.json').read_text(encoding='utf-8-sig')
        self.assertNotIn(str(ROOT), manifest_text)
        entries = {item['path']: item for item in manifest['files']}
        for required in ('standalone.py', 'migration.py', 'recovery.py',
                         'relay_repair.py', 'isolated_check.py', 'RelayHarborRepair.cmd',
                         'firefox_gate.py', 'rh_pyyaml/__init__.py',
                         'RelayHarbor.exe',
                         'mihomo/mihomo-windows-amd64-v1.exe'):
            self.assertIn(required, entries)
        for rel, item in entries.items():
            path = package / rel
            self.assertTrue(path.is_file(), rel)
            self.assertEqual(path.stat().st_size, item['bytes'], rel)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                             item['sha256'], rel)
        for name in ('standalone.py', 'migration.py', 'recovery.py',
                     'residential_policy.py', 'firefox_binding.py'):
            self.assertEqual((package / name).read_bytes(),
                             (ROOT / 'windows' / name).read_bytes(), name)
        self.assertEqual((package / 'browser_proxy.py').read_bytes(),
                         (ROOT / 'shared' / 'browser_proxy.py').read_bytes())
        with tempfile.TemporaryDirectory(prefix='rh-t11-pkg-') as temp:
            root = Path(temp)
            copied = root / 'RunnerPackage'
            shutil.copytree(str(package), str(copied))
            self.assertNotIn(str(ROOT).lower(), str(copied).lower())
            probe = subprocess.run(
                [sys.executable, '-I', '-S', '-B', '-X', 'utf8', '-c',
                 'import sys;sys.path.insert(0,sys.argv[1]);'
                 'import standalone;print(standalone.__file__);'
                 'print(standalone.PACKAGE_VERSION)', str(copied)],
                cwd=str(copied), capture_output=True, timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stderr[-1000:])
            lines = probe.stdout.decode('utf-8').splitlines()
            self.assertTrue(Path(lines[0]).resolve().is_relative_to(copied.resolve()))
            self.assertEqual(lines[1], version)
            yaml_path = root / 'fixture.yaml'
            yaml_path.write_text(
                'proxies:\n- {name: A, type: http, server: 127.0.0.1, port: 39002}\n'
                'rules:\n- MATCH,DIRECT\n', encoding='utf-8')
            commands = [
                {'action': 'import', 'source': str(yaml_path)},
                {'action': 'connect', 'port': 0},
                {'action': 'read'},
                {'action': 'disconnect'},
                {'action': 'connect', 'port': 0},
                {'action': 'disconnect'},
            ]
            env = dict(os.environ, RH_STANDALONE_DATA=str(root / 'data'),
                       RH_STANDALONE_V2=str(root / 'no-v2'))
            run = subprocess.run(
                [sys.executable, '-I', '-S', '-B', '-X', 'utf8', 'standalone.py'],
                input=''.join(json.dumps(c) + '\n' for c in commands).encode(),
                cwd=str(copied), env=env, capture_output=True, timeout=90)
            self.assertEqual(run.returncode, 0, run.stderr[-2000:])
            replies = [json.loads(line) for line in run.stdout.splitlines()]
            self.assertEqual(len(replies), len(commands))
            for reply in replies:
                self.assertEqual(reply.get('error', ''), '', reply)
            self.assertTrue(replies[2]['connected'])
            self.assertEqual(replies[2]['betaVersion'], version)
            self.assertFalse(replies[3]['connected'])
            self.assertTrue(replies[4]['connected'])
            self.assertFalse(replies[5]['connected'])
            self.assertFalse(any((root / 'data' / 'cores').glob('rh-core-*'))
                             if (root / 'data' / 'cores').exists() else False)
            inspect = subprocess.run(
                [sys.executable, '-I', '-S', '-B', '-X', 'utf8', 'relay_repair.py',
                 '--data-root', str(root / 'data'), '--inspect'],
                cwd=str(copied), capture_output=True, timeout=30)
            self.assertEqual(inspect.returncode, 0, inspect.stderr[-1000:])
            report = json.loads(inspect.stdout.decode('utf-8'))
            self.assertIn('required', report)
            self.assertIn('options', report)
            record('T11-C-package.json', {
                'package': copied.name, 'manifest_files': len(entries),
                'version': version, 'outside_repo': True, 'module_path_in_copy': True,
                'protocol_import_connect_read_disconnect_restart': True,
                'repair_cli_inspect': True, 'no_embedded_python_path': True})

    @unittest.skipUnless(os.name == 'nt' and t05.CANDIDATE.is_file(),
                         'Windows real DPAPI required')
    def test_windows_real_dpapi_migration_and_rollback(self):
        from test_core_host import CANDIDATE_SHA256, CANDIDATE_VERSION
        with tempfile.TemporaryDirectory(prefix='rh-t11-mig-') as temp:
            base = Path(temp)
            v2, v3 = base / 'v2', base / 'v3'
            v2.mkdir()
            profile = base / 'ffprofile'
            profile.mkdir()
            prefs_original = b'user_pref("network.proxy.type", 0);\nuser_pref("keep", 1);\n'
            (profile / 'prefs.js').write_bytes(prefs_original)
            apps = []
            for name in ('Orig.exe', 'Res.exe', 'firefox.exe'):
                path = base / name
                path.write_bytes(b'fixture')
                apps.append(str(path))
            free = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
            free.close()
            record_obj = {'directory': str(profile.resolve()), 'port': port,
                          'identity': [], 'original': {}, 'created': True,
                          'separator': False}
            with firefox_binding.change(record_obj, True):
                pass
            user_before = (profile / 'user.js').read_bytes()
            state = {
                'version': 1, 'rev': 2,
                'profile': {'type': 'http', 'server': '127.0.0.1', 'port': 39005,
                            'username': 'u', 'password': V2_PASSWORD},
                'apps': [
                    {'path': apps[0], 'policy': 'original'},
                    {'path': apps[1], 'policy': 'residential', 'adapter': 'process'},
                    {'path': apps[2], 'policy': 'residential', 'adapter': 'firefox',
                     'directory': str(profile.resolve())},
                ],
                'mode': 'global', 'enabled': True, 'firefox': record_obj,
            }
            (v2 / 'state.bin').write_bytes(
                standalone.dpapi_protect(
                    json.dumps(state, ensure_ascii=False).encode('utf-8'), False))
            before = hashes(v2)
            preview = migration.preview(v2, v3, standalone.dpapi_protect)
            self.assertTrue(preview['ok'], preview['blockers'])
            self.assertNotIn(V2_PASSWORD, json.dumps(preview, ensure_ascii=False))
            result = migration.apply_migration(
                v2, v3, standalone.dpapi_protect, confirm=True,
                expected_plan=preview['plan_id'])
            self.assertTrue(result['ok'], result)
            cfg = residential_policy.ResidentialStore(
                v3 / 'residential.bin', standalone.dpapi_protect).load()
            self.assertEqual(cfg['profile']['password'], V2_PASSWORD)
            self.assertEqual(len(cfg['apps']), 3)
            self.assertEqual(cfg['firefox']['port'], port)
            self.assertEqual((profile / 'user.js').read_bytes(), user_before)
            self.assertEqual((profile / 'prefs.js').read_bytes(), prefs_original)
            self.assertEqual(hashes(v2), before)
            rollback = migration.rollback_migration(
                v2, v3, standalone.dpapi_protect, confirm=True)
            self.assertTrue(rollback['ok'])
            self.assertFalse((v3 / 'residential.bin').exists())
            self.assertEqual(hashes(v2), before)
            self.assertTrue(firefox_binding.matches(record_obj))
            record('T11-A-real-dpapi-migration.json', {
                'dpapi_preview_ok': True, 'dpapi_migrate_ok': True,
                'password_encrypted': True, 'firefox_marker_single': True,
                'v2_hashes_unchanged': True, 'rollback_ok': True,
                'legacy_marker_still_matches': True})


if __name__ == '__main__':
    unittest.main()
