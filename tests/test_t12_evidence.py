"""The guest verifier must reject partial handshakes and changed system state."""
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from t12_verify import verify


class EvidenceCheck(unittest.TestCase):
    def test_reject_partial_or_mismatched_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def make_kit(script):
                (root / 't12_guest.ps1').write_bytes(script)
                with ZipFile(root / 'T12.zip', 'w') as archive:
                    archive.writestr('t12_guest.ps1', script)
            make_kit(b'legacy')
            events = ['BEGIN build=0', 'BASELINE_OK', 'INSTALLED', 'CLIENT_FINISHED rc=0', 'CLIENT_DROPPED', 'RESTART_CHECK_OK',
                      'REMOVED', 'LAB_NETWORK_STATE_MATCH']
            audit = root / 'audit.log'
            audit.write_text(''.join('time ' + x + '\n' for x in events))
            baseline = {key: '-'.join(['AA'] * 32)
                        for key in ('dns', 'firewall', 'interfaces', 'routes', 'services', 'proxy')}
            for name in ('before', 'after'):
                (root / f'network-{name}.json').write_text(json.dumps(baseline))
            service = root / 'service.log'
            marker = 'b' * 32
            second = 'c' * 32
            flow = ('SERVICE_READY\nAUTH_OK RH03P\nCORE_STARTED pid=123\nADAPTER_UP ' + marker
                    + '\nTUN_ADDRESSES v4=True v6=True\n'
                    + ''.join(f'SINK_{key} {marker}\n' for key in ('TCP4', 'TCP6', 'UDP', 'DNS'))
                    + 'CLIENT_ACK=True v4=1 v6=1 udp=1 dns=1 unexpected=0\nOWNED_CORE_STOPPED\n'
                    + f'AUTH_OK RH03P\nCORE_STARTED pid=123\nADAPTER_UP {second}\nTUN_ADDRESSES v4=True v6=True\n'
                    + f'SINK_TCP4 {second}\nOWNER_LOST {second}\n'
                    + 'OWNED_CORE_STOPPED\nSERVICE_READY\nAUTH_OK RH03S\n')
            service.write_text(flow)
            self.assertEqual(verify(root, root)['request_id'], marker)
            (root / 't12_guest.ps1').write_bytes(b'mismatch')
            with self.assertRaisesRegex(ValueError, 'does not match'):
                verify(root, root)
            make_kit(b'Test-LiveStop')
            with self.assertRaisesRegex(ValueError, 'lifecycle'):
                verify(root, root)
            make_kit(b'legacy')
            for bad in [flow.replace('OWNER_LOST', 'missing'), flow.replace('SINK_DNS', 'missing'), flow.replace('unexpected=0', 'unexpected=1'),
                        flow.replace(marker, 'a' * 32, 1), flow + 'IPC_ERROR\n',
                        flow.replace('SINK_TCP6', 'CORE SINK_TCP6'),
                        flow.replace('CORE_STARTED pid=123', 'CORE_STARTED'),
                        flow.replace('OWNER_LOST', 'OWNER_LOSTX'),
                        flow.replace('OWNED_CORE_STOPPED\n', '', 1) + 'OWNED_CORE_STOPPED\n']:
                service.write_text(bad)
                with self.assertRaises(ValueError):
                    verify(root, root)
            service.write_text(flow)
            audit.write_text(audit.read_text().replace('rc=0', 'rc=2'))
            with self.assertRaises(ValueError):
                verify(root, root)
            audit.write_text(audit.read_text().replace('rc=2', 'rc=0'))
            baseline['routes'] = 'changed'
            (root / 'network-after.json').write_text(json.dumps(baseline))
            with self.assertRaises(ValueError):
                verify(root, root)
