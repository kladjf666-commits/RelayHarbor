"""Unprivileged audit-token, signature, reconnect and rollback checks on Unix sockets."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import plistlib
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

SRC = Path(__file__).resolve().parent
APP = Path(sys.argv.pop(1)).resolve()
RES = APP / 'Contents/Resources'
sys.path.insert(0, str(RES))
import backend
import network


class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir='/tmp')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = root = Path(cls.temp.name)
        cls.sock = str(root / 'launch.sock')
        cls.helper = root / 'helper'
        cls.client = root / 'gui'
        subprocess.run(['xcrun', 'swiftc', '-D', 'FIXTURE', SRC / 'system_proxy.swift', '-o', cls.helper], check=True)
        source = (SRC / 'HelperChannel.swift').read_text().replace(network.SERVICE_SOCKET, cls.sock)
        source += """
signal(SIGPIPE, SIG_IGN)
guard requestNetworkHelper(CommandLine.arguments[1], backend: getppid()) else { exit(3) }
_ = readLine()
"""
        (root / 'main.swift').write_text(source)
        subprocess.run(['xcrun', 'swiftc', root / 'main.swift', '-o', cls.client], check=True)
        subprocess.run(['codesign', '-f', '-s', '-', '-i', 'io.relayharbor.standalone', '--options', 'runtime',
                        cls.client], check=True)
        info = subprocess.run(['codesign', '-dvvv', cls.client], capture_output=True, text=True, check=True)
        cls.cdhash = re.search(r'^CDHash=(\w+)$', info.stderr, re.M)[1]
        cls.core = backend.Core(root, RES / 'mihomo', (RES / 'mihomo.sha256').read_text().strip(), RES / 'check-socket')

    def test_service(self):
        fixture = self.root / 'fixture.plist'
        initial = dict(wifi=dict(HTTPEnable=0, HTTPPort=9191))
        fixture.write_bytes(plistlib.dumps(initial))
        with socket.socket(socket.AF_UNIX) as activation, socket.socket(socket.AF_UNIX) as server:
            activation.bind(self.sock)
            activation.listen()
            server.bind(str(self.root / 'control'))
            server.listen()
            server.settimeout(4)
            token = self.root.name[3:]
            for attempt in ('reject', 'crash', 'relaunch'):
                good = attempt != 'reject'
                with subprocess.Popen([self.helper, 'fixture-session', self.cdhash if good else '0'*40],
                                      cwd=self.root, stdin=activation) as daemon, \
                        subprocess.Popen([self.client, token], stdin=subprocess.PIPE) as gui:
                    try:
                        if good:
                            with server.accept()[0] as stream, stream.makefile('rb') as reader:
                                stream.settimeout(3)
                                stream.sendall((12345).to_bytes(2, 'big'))
                                self.assertTrue(reader.readline().startswith(b'PLAN '))
                                stream.sendall(b'\x01')
                                self.assertEqual(reader.readline(), b'READY\n')
                                self.assertEqual(plistlib.loads(fixture.read_bytes())['wifi']['HTTPPort'], 12345)
                                if attempt == 'relaunch':
                                    stream.sendall(b'\0')
                                    self.assertEqual(reader.readline(), b'RESTORED\n')
                        self.assertEqual(daemon.wait(timeout=4), 0 if good else 5)
                        self.assertEqual(plistlib.loads(fixture.read_bytes()), initial)
                    finally:
                        gui.stdin.close()
                        if daemon.poll() is None:
                            daemon.kill()

    @unittest.skipUnless(os.getenv('RELAY_TEST_LAUNCHD') == '1', 'opt-in temporary user launchd fixture')
    def test_user_launchd(self):
        # The temporary LaunchAgent can only access the fixture store. Never
        # install into Library or use the real daemon label or socket here.
        domain = 'gui/' + str(os.getuid())
        name = 'io.relayharbor.test.' + uuid.uuid4().hex
        plist = self.root / (name + '.plist')
        definition = network.service_definition()
        definition.update(Label=name, ProgramArguments=[str(self.helper), 'daemon', str(os.getuid()), self.cdhash],
                          WorkingDirectory=str(self.root))
        definition.pop('AssociatedBundleIdentifiers')
        definition['Sockets']['Control']['SockPathName'] = self.sock
        fixture = self.root / 'fixture.plist'
        initial = dict(wifi=dict(HTTPEnable=0, HTTPPort=8888))
        fixture.write_bytes(plistlib.dumps(initial))
        plist.write_bytes(plistlib.dumps(definition))
        Path(self.sock).unlink(missing_ok=True)
        (self.root / 'control').unlink(missing_ok=True)
        subprocess.run(['/bin/launchctl', 'bootstrap', domain, plist], check=True)
        try:
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(self.root / 'control'))
                server.listen()
                server.settimeout(8)
                deadline = time.monotonic() + 5
                while not Path(self.sock).exists() and time.monotonic() < deadline:
                    time.sleep(.05)
                for i in range(3):
                    if i == 2:
                        time.sleep(18)  # allow the existing daemon to time out
                    with subprocess.Popen([self.client, self.root.name[3:]], stdin=subprocess.PIPE) as gui:
                        try:
                            with server.accept()[0] as stream, stream.makefile('rb') as reader:
                                stream.settimeout(5)
                                stream.sendall((12345+i).to_bytes(2, 'big'))
                                self.assertTrue(reader.readline().startswith(b'PLAN '))
                                stream.sendall(b'\x01')
                                self.assertEqual(reader.readline(), b'READY\n')
                                self.assertEqual(plistlib.loads(fixture.read_bytes())['wifi']['HTTPPort'], 12345+i)
                                if i != 1:
                                    stream.sendall(b'\0')
                                    self.assertEqual(reader.readline(), b'RESTORED\n')
                        finally:
                            gui.stdin.close()
                self.assertEqual(plistlib.loads(fixture.read_bytes()), initial)
        finally:
            subprocess.run(['/bin/launchctl', 'bootout', domain + '/' + name], check=True)

    def test_installer(self):
        definition = network.service_definition()
        self.assertEqual(definition['ProgramArguments'][2], str(os.getuid()))
        self.assertNotIn('KeepAlive', definition)
        script = network.installation_command(definition)
        subprocess.run(['/bin/sh', '-n'], input=script, text=True, check=True)
        self.assertNotIn('serve-tun', script)
        self.assertNotIn('sudoers', script)
        self.assertNotIn('mihomo', script)
        with patch.object(network, 'wait_for_socket'), patch.object(network, 'installed', side_effect=[False, True, True]), \
                patch.object(network, 'service_definition', return_value=definition), \
                patch.object(network.subprocess, 'call', return_value=0), \
                patch.object(network.subprocess, 'run') as ask, redirect_stdout(io.StringIO()) as messages:
            for token in ['abc12345', 'abc34567']:
                network.authorize_proxy('/tmp/tmp' + token + '/control', self.core)
            ask.assert_called_once()
            self.assertEqual([json.loads(x)['networkHelper'] for x in messages.getvalue().splitlines()],
                             ['abc12345', 'abc34567'])

    def test_denied(self):
        with patch.object(network, 'installed', return_value=False), \
                patch.object(network, 'service_definition', return_value=network.service_definition()), \
                patch.object(network.subprocess, 'call', return_value=0), \
                patch.object(network.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'denied')), \
                redirect_stdout(io.StringIO()) as messages:
            with self.assertRaises(backend.CoreError):
                network.authorize_proxy('/tmp/tmpabc12345/control', self.core)
            self.assertEqual(messages.getvalue(), '')


if __name__ == '__main__':
    unittest.main()
