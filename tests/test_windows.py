"""Windows-only gateway/WinForms integration. Private files and loopback sockets only."""
import asyncio
import contextlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import gateway

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'win32', 'Windows only')
class Windows(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = Path(folder.name)/'WindowsTests.exe'
        compilers = [Path(os.environ['WINDIR'])/'Microsoft.NET'/arch/'v4.0.30319'/'csc.exe'
                     for arch in ('Framework64', 'Framework')]
        compiler = next((c for c in compilers if c.is_file()), None)
        if not compiler:
            raise unittest.SkipTest('Local .NET Framework compiler unavailable')
        subprocess.run([compiler, '/nologo', '/utf8output', '/main:RelayHarbor.WindowsTests',
                        '/r:System.Drawing.dll', '/r:System.Windows.Forms.dll', '/r:System.Web.Extensions.dll',
                        '/out:'+str(cls.exe), ROOT/'windows/MainForm.cs', ROOT/'tests/windows_ui.cs'],
                       check=True, timeout=30)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.runtime = self.root/'RelayHarbor/browser-switch'
        self.runtime.mkdir(parents=True)
        (self.runtime/'residential.json').write_text('{"type":"http","server":"fixture.invalid","port":8080}')
        mode = patch.object(gateway, 'MODE', self.runtime/'browser-mode')
        mode.start()
        self.addCleanup(mode.stop)

    def check_ui(self, state):
        gateway.MODE.write_text('strict-clash')
        p = subprocess.run([self.exe, self.root, state], capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stderr.decode(errors='replace')[-1400:])

    async def start_listener(self, port):
        published = asyncio.get_running_loop().create_future()
        original = gateway.listener_state

        @contextlib.contextmanager
        def signal(value):
            with original(value) as publish:
                def notify(state):
                    publish(state)
                    published.set_result(state)
                yield notify if publish else None

        with patch.object(gateway, 'listener_state', signal):
            task = asyncio.create_task(gateway.browser_listener(port))
            self.addAsyncCleanup(self.stop_listener, task)
            done, _ = await asyncio.wait((task, published), timeout=4, return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                await task
            self.assertIn(published, done)
            self.assertFalse(task.done())
            return task, published.result()

    async def stop_listener(self, task):
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_listener_and_duplicate(self):
        task, state = await self.start_listener(0)
        self.assertEqual(state, b'ready')
        child = """import gateway, sys
from pathlib import Path
gateway.MODE=Path(sys.argv[1])
with gateway.listener_state(b'conflict') as publish:
    assert publish is None
"""
        await asyncio.to_thread(subprocess.run, [sys.executable,'-B','-c',child,gateway.MODE],
                                cwd=ROOT, timeout=10, check=True)
        await asyncio.to_thread(self.check_ui,'Ready')
        await self.stop_listener(task)
        await asyncio.to_thread(self.check_ui,'Offline')

    async def test_conflict_without_probe(self):
        with socket.socket() as foreign:
            foreign.bind(('127.0.0.1', 0))
            foreign.listen()
            foreign.setblocking(False)
            task, state = await self.start_listener(foreign.getsockname()[1])
            self.assertEqual(state, b'conflict')
            await asyncio.to_thread(self.check_ui,'Conflict')
            self.assertFalse(task.done())
            with self.assertRaises(BlockingIOError):
                foreign.accept()

    async def test_missing_lease_and_bind_failure(self):
        with patch.object(asyncio, 'start_server', side_effect=OSError('network unavailable')):
            await asyncio.wait_for(gateway.browser_listener(0),2)
        await asyncio.to_thread(self.check_ui,'Offline')
        with patch.object(gateway,'listener_state',side_effect=PermissionError()):
            await asyncio.wait_for(gateway.browser_listener(0),2)
        await asyncio.to_thread(self.check_ui,'Offline')

    async def test_crashed_owner(self):
        child = """import os, gateway, sys
from pathlib import Path
gateway.MODE=Path(sys.argv[1])
with gateway.listener_state(b'ready'):
    os._exit(17)
"""
        p = await asyncio.to_thread(subprocess.run, [sys.executable, '-B', '-c', child, gateway.MODE],
                                    cwd=ROOT, timeout=10)
        self.assertEqual(p.returncode, 17)
        self.assertTrue((self.runtime/'gateway.lock').exists())
        await asyncio.to_thread(self.check_ui,'Offline')

    def test_writes_and_save_guards(self):
        self.check_ui('save')

    def test_queued_switch_and_timeout(self):
        self.check_ui('queue')
