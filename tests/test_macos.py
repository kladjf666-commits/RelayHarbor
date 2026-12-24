"""macOS-specific IPC and service tests. Only private fixtures are used."""
import asyncio
import errno
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from shared import control
from macos.legacy import gateway


@unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
class MacIPC(unittest.TestCase):
    def setUp(self):
        # Keep the pathname within sockaddr_un's length limit on macOS.
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get('RELAY_TEST_TMP','/tmp'))
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        service = self.root/'svc'
        self.primary = service/str(os.getuid())/'verge-mihomo.sock'
        self.primary.parent.mkdir(parents=True)
        self.fallback = self.root/'verge-mihomo.sock'
        for mock in (patch.object(control, 'SERVICE_ROOT', service),
                     patch.object(tempfile, 'gettempdir', return_value=str(self.root))):
            mock.start()
            self.addCleanup(mock.stop)

    def fixture(self, path):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.settimeout(2)
        sock.bind(str(path))
        sock.listen(1)
        return sock

    def test_controller(self):
        self.fixture(self.fallback)
        self.assertEqual(control.unix_endpoint(), str(self.fallback))
        listener = self.fixture(self.primary)
        self.assertEqual(control.unix_endpoint(), str(self.primary))
        requests = []

        def respond():
            client, _ = listener.accept()
            with client, client.makefile('rb') as reader:
                client.settimeout(2)
                requests.append(reader.readline())
                while reader.readline() not in (b'\r\n', b''):
                    pass
                client.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n{"mode":"rule"}')

        worker = threading.Thread(target=respond)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.assertEqual(control.call('/configs'), {'mode':'rule'})
        self.assertEqual(requests,[b'GET /configs HTTP/1.1\r\n'])

    def test_invalid_primary_never_uses_fallback(self):
        self.fixture(self.fallback)
        self.primary.symlink_to(self.fallback)
        with self.assertRaises(ValueError):
            control.unix_endpoint()
        self.primary.unlink()
        self.primary.touch()
        with self.assertRaises(ValueError):
            control.unix_endpoint()
        self.primary.unlink()
        with patch.object(os, 'getuid', return_value=os.getuid()+1), self.assertRaises(ValueError):
            control.unix_endpoint()

    def test_staged_upgrade_waits_for_user_reload(self):
        config=self.root/'local.yaml'
        marker=self.root/'legacy-gateway.pid'
        marker.write_text('123')
        config.write_text('住宅助手 · 中转',encoding='utf8')
        with patch.multiple(control, RUNTIME=self.root, CONFIG=config), \
             patch.object(control,'select',return_value='legacy') as select, \
             patch('subprocess.run') as launch:
            launch.return_value.stdout=b'  pid = 123\n'
            self.assertFalse(control.finish_mac_upgrade())
            select.assert_not_called()
            config.write_text('mode: rule')
            self.assertFalse(control.finish_mac_upgrade())
            self.assertTrue(marker.exists())
            self.assertTrue(all(c.args[0][1]=='print' for c in launch.call_args_list))
            select.return_value='off'
            self.assertTrue(control.finish_mac_upgrade())
            self.assertFalse(marker.exists())
            self.assertEqual(launch.call_args.args[0],['/bin/launchctl','kickstart','-k',
                             f'gui/{os.getuid()}/local.oregon.browser-switch'])
            self.assertFalse(control.finish_mac_upgrade())
            self.assertTrue(all(c.args==('read',) for c in select.call_args_list))

    def test_private_records_survive_interrupted_write(self):
        path = self.root/'route'
        control.private_write(path, 'previous')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        before = set(self.root.iterdir())
        with patch.object(Path, 'replace', side_effect=OSError), self.assertRaises(OSError):
            control.private_write(path, 'next')
        self.assertEqual(path.read_text(), 'previous')
        self.assertEqual(set(self.root.iterdir()),before)


@unittest.skipUnless(sys.platform == 'darwin', 'macOS only')
class MacListener(unittest.IsolatedAsyncioTestCase):
    async def test_conflict(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(gateway,'MODE',Path(tmp)/'browser-mode'):
            with patch.object(asyncio,'start_server',side_effect=OSError(errno.EADDRINUSE, 'in use')):
                task = asyncio.create_task(gateway.browser_listener(0))
                try:
                    await asyncio.sleep(0)
                    self.assertEqual((Path(tmp)/'gateway.lock').read_bytes(), b'conflict')
                    self.assertFalse(task.done())
                finally:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
