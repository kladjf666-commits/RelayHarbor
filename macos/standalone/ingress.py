"""Route only TCP streams whose client socket can be attributed on this Mac."""

import asyncio
from pathlib import Path
import os
import secrets
import subprocess
import threading

import residential_policy as rp
from bridge import DarwinHome
from core_host import CoreError
from core import LOOPBACK


def application(path, policy):
    if policy not in ('original', 'residential') or not isinstance(path, str) or not path.startswith('/'):
        raise CoreError('请选择应用及有效的分流策略。')
    executable = Path(path).resolve(strict=True)
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise CoreError('应用入口无法执行。')
    with executable.open('rb') as stream:
        if stream.read(4) not in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
            raise CoreError('脚本由共享宿主执行，无法按脚本路径识别。')
    if executable.name.lower() in ('sh', 'zsh', 'bash', 'python', 'python3', 'node', 'java',
                                   'osascript', 'firefox', 'xpcproxy', 'perl', 'ruby'):
        raise CoreError('共享宿主或浏览器个人配置无法按此入口单独识别。')
    return {'path': str(executable), 'policy': policy}


def scope(path):
    # Include embedded helpers only for the outermost enclosing application.
    for parent in reversed(Path(path).parents):
        if parent.suffix.lower() == '.app':
            return str(parent)
    return path


class MacPolicy(rp.PolicyBuilder):
    """Generate fresh, private inbound names for each verified configuration."""

    def __init__(self, *args, branches=(), browser=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.branches = set(branches)
        self.browser = browser
        self.ports = {}

    def before_load(self, host):
        if self.xray:
            self.xray.owner = host
        super().before_load(host)

    def close(self):
        if self.xray:
            self.xray.stop()

    def compile(self, model):
        if self.residential_enabled and (self.profile or {}).get('engine') == 'xray':
            excluded = {*self.own_ports, self.port, self.profile['port']}
            port = rp._free_loopback_port(excluded)
            self.xray = DarwinHome(self.residential_front, port, rp._free_loopback_port(excluded | {port}))
        payload = super().compile(model)
        strict = self.residential_enabled and ('residential' in self.branches or self.browser)
        if strict:
            if self.residential_front not in model.proxy_names():
                raise CoreError('请在「节点」为「仅住宅 IP」应用选择固定节点。')
            before = len(self._chain_nodes)
            self._front_chain(self._validated_profile)
            if before != len(self._chain_nodes):
                payload['proxies'].append(self._chain_nodes[-1])
                if not before:
                    payload['proxy-groups'].append({'name': 'GLOBAL', 'type': 'select', 'proxies': ['REJECT']})
        listeners = list(payload.get("listeners", []))
        if self.browser and strict:
            self.firefox_listener = self._make_firefox_listener(self._validated_profile)
            listeners.append(self.firefox_listener)
        self.ports = {}
        for branch in sorted(self.branches):
            if branch == 'residential' and not strict:
                continue
            name = 'RelayHarbor-' + secrets.token_hex(8)
            port = rp._free_loopback_port((*self.own_ports, self.port, *(x['port'] for x in listeners)))
            inbound = dict(name=name, type='mixed', listen=LOOPBACK, port=port, udp=False)
            if branch == 'original':
                payload.setdefault('sub-rules', {}).update(rp._clone_original_branch(model))
                payload['rules'][:0] = [
                    f'SUB-RULE,(IN-NAME,{name}),{rp.ORIGINAL_SUBREPORT}',
                    f'IN-NAME,{name},REJECT']
            else:
                inbound['proxy'] = rp.FRONT_EXIT_NAME
                payload['rules'].insert(0, f'IN-NAME,{name},REJECT')
            listeners.append(inbound)
            self.ports[branch] = port
        payload['listeners'] = listeners
        return payload

    def verify(self, model, actual_rules):
        super().verify(model, actual_rules)
        for rule, actual in zip(self.payload['rules'], actual_rules):
            if rule.startswith('IN-NAME,') and actual['payload'] != rule.split(',')[1]:
                raise CoreError('应用入口规则回读不一致。')

    def validate_live_chain(self, model, groups, proxies):
        super().validate_live_chain(model, groups, proxies)
        for name, front in self.atlas_dialers().items():
            if not self.xray and proxies[name].get('dialer-proxy') != front:
                raise CoreError('住宅线路使用的节点与预期不一致。')

    def verify_ports(self, core):
        for entry in self.payload.get('listeners', []):
            if not core.owns(entry['port'], wait=0.5):
                raise CoreError('无法核验应用代理入口。')


class AppGate:
    """An explicit loopback TCP proxy. Revocation also aborts pending handshakes."""

    def __init__(self, core, port, apps):
        self.core = core
        self.apps = {scope(row['path']): row for row in apps}
        self.reason = ''
        self.routes = None
        self.sessions = {}
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        try:
            self.server = self._wait(asyncio.start_server(self._accept, LOOPBACK, port))
            self.port = self.server.sockets[0].getsockname()[1]
        except Exception:
            self.close()
            raise CoreError('应用分流端口已被占用。') from None

    def _wait(self, task):
        return asyncio.run_coroutine_threadsafe(task, self.loop).result(timeout=5)

    async def _replace(self, routes):
        self.routes = None
        sessions = list(self.sessions)
        for task in sessions:
            for stream in self.sessions[task]:
                stream.transport.abort()
            task.cancel()
        await asyncio.gather(*sessions, return_exceptions=True)
        self.routes = routes
        self.reason = ''

    def revoke(self):
        self._wait(self._replace(None))

    def arm(self, policy):
        policy.verify_ports(self.core)
        self._wait(self._replace(dict(policy.ports, default=self.core.port)))

    def close(self):
        try:
            if hasattr(self, 'server'):
                self.loop.call_soon_threadsafe(self.server.close)
                self.revoke()
                self._wait(self.server.wait_closed())
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()

    def _route(self, peer):
        result = subprocess.run([self.core.socket_tool, '--client', str(peer), str(self.port)],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2)
        if result.returncode or not result.stdout:
            raise CoreError('连接进程归属不明确，已拒绝。')
        if any(not Path(row['path']).is_file() or os.path.realpath(row['path']) != row['path']
               for row in self.apps.values()):
            raise CoreError('应用入口已移动，请断开后重新选择，当前拒绝转发。')
        path = scope(os.fsdecode(result.stdout))
        if path in self.apps:
            return self.apps[path]['policy']
        # APFS can preserve different case or Unicode spellings for the same file.
        for candidate, row in self.apps.items():
            if os.path.samefile(path, candidate):
                return row['policy']
        return 'default'

    async def _accept(self, reader, writer):
        task = asyncio.current_task()
        streams = [writer]
        self.sessions[task] = streams
        try:
            if self.routes is None or len(self.sessions) > 128:
                return
            peer = writer.get_extra_info('peername')[1]
            branch = await asyncio.to_thread(self._route, peer)
            port = self.routes.get(branch)
            if not port:
                self.reason = '住宅未开启，已拒绝仅住宅应用。'
                return
            # Never relay SOCKS UDP ASSOCIATE, which could outlive this TCP gate.
            first = await asyncio.wait_for(reader.readexactly(1), 5)
            socks = first == b'\x05'
            if socks:
                methods = await asyncio.wait_for(reader.readexactly(1), 5)
                first += methods + await asyncio.wait_for(reader.readexactly(methods[0]), 5)
            elif not first.isalpha():
                raise CoreError('仅支持 HTTP 或 SOCKS5 TCP 请求。')
            incoming, outgoing = await asyncio.wait_for(asyncio.open_connection(LOOPBACK, port), 2)
            streams.append(outgoing)
            local = outgoing.get_extra_info('sockname')[1]
            if not await asyncio.to_thread(self.core.owns, port, local, wait=0.4):
                raise CoreError('无法确认本次代理连接归属，已拒绝。')

            outgoing.write(first)
            if socks:
                answer = await asyncio.wait_for(incoming.readexactly(2), 5)
                if answer != b'\x05\x00':
                    raise CoreError('SOCKS5 协商失败。')
                writer.write(answer)
                command = await asyncio.wait_for(reader.readexactly(3), 5)
                if command != b'\x05\x01\x00':
                    raise CoreError('应用分流只支持 SOCKS5 CONNECT。')
                outgoing.write(command)

            async def pump(source, target):
                while True:
                    data = await source.read(65536)
                    if not data:
                        target.write_eof()
                        return
                    target.write(data)
                    await target.drain()

            copies = [asyncio.create_task(pump(reader, outgoing)), asyncio.create_task(pump(incoming, writer))]
            try:
                await asyncio.gather(*copies)
            finally:
                for copy in copies:
                    copy.cancel()
                await asyncio.gather(*copies, return_exceptions=True)
        except CoreError as exc:
            self.reason = str(exc)
        except (OSError, subprocess.SubprocessError, asyncio.TimeoutError, asyncio.IncompleteReadError, RuntimeError):
            self.reason = '进程识别或连接转发失败，已关闭请求。'
        finally:
            for stream in streams:
                stream.close()
            del self.sessions[task]
