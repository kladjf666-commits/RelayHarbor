"""Private stdin/stdout channel owned by the desktop process; no control socket."""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import engine
import firefox_binding
import browser_proxy
import routing
from strict import StrictIngress


class Session:
    def __init__(self, execute, api):
        self.execute=execute
        self.api=api
        self.gate=None
        self.port=None
        self.hold=False
        self.note=''
        self.record=None
        self.watch=False
        self.serial=asyncio.Lock()

    async def stop(self):
        if self.gate:
            await self.gate.close()
        self.port=self.gate=None

    async def start(self,port):
        if self.gate and self.port==port:
            return
        await self.stop()
        gate=StrictIngress(dict(call=self.api,PREFIX=routing.TAG,pinned_entry=None))
        try:
            self.port=await gate.listen(port)
        except OSError:
            raise engine.Problem('Firefox 入口被占用，无法确认代理路径，请暂停访问。')
        self.gate=gate

    async def command(self,cmd):
        async with self.serial:
            return await self._command(cmd)

    async def _command(self,cmd):
        action=cmd['action']
        if action=='off':
            self.hold=True
        if self.gate and action not in ('read','watch'):
            self.gate.revoke()
        adding=(action in ('add','change') and cmd.get('policy')=='residential' and
                Path(cmd.get('path','')).name.lower()=='firefox.exe')
        new=adding and self.gate is None
        try:
            if new:
                await self.start(0)
            reply,state=await asyncio.to_thread(self.execute,cmd,self.port)
            self.watch=bool(reply.get('hasProcessGuard'))
        except Exception:
            if new:
                await self.stop()
            elif self.gate:
                self.gate.revoke()
            raise
        self.record=state.get('firefox')
        if action=='on':
            self.hold=False
        if not self.record:
            await self.stop()
            return reply
        try:
            await self.start(self.record['port'])
            if not firefox_binding.matches(self.record):
                raise engine.Problem('Firefox 代理配置已改变，入口已停用。')
            if not state['enabled'] or self.hold or not reply['synced']:
                self.gate.revoke()
                self.note='住宅关闭 · 入口阻断' if not state['enabled'] else '路由未确认 · 入口阻断'
            else:
                entry=state.get('entry')
                if not entry:
                    raise browser_proxy.Blocked()
                if self.gate.pinned!=entry:
                    self.gate.controller['pinned_entry']=entry
                    await self.gate.arm(entry)
                self.note=('最近核验 '+self.gate.last_verified if self.gate.last_verified
                           else '入口就绪 · 等待核验')
                if self.gate.rejected:
                    self.note+=' · 已拒绝 '+str(self.gate.rejected)
        except Exception as exc:
            if self.gate:
                self.gate.revoke()
            self.note=str(exc) if isinstance(exc,engine.Problem) else '链路未核验 · 入口阻断'
        reply['firefoxStatus']=self.note
        return reply

    async def monitor(self):
        while True:
            await asyncio.sleep(1)
            if self.watch and not self.serial.locked():
                try:
                    await self.command({'action':'watch'})
                except Exception:
                    # Keep checking after controller restarts and temporary I/O failures.
                    if self.gate:
                        self.gate.revoke()
            gate=self.gate
            if not gate or not gate.pinned:
                continue
            generation=gate.epoch
            try:
                entry=await asyncio.wait_for(asyncio.to_thread(browser_proxy.route,gate.controller),3)
                if entry!=gate.pinned or not firefox_binding.matches(self.record):
                    raise browser_proxy.Blocked()
            except Exception:
                if self.gate is gate and gate.epoch==generation:
                    gate.revoke()


def create_session(runtime=None):
    if runtime is None:
        runtime = engine.legacy_runtime()
    return Session(runtime.execute, runtime.api)


async def main(runtime=None):
    session=create_session(runtime)
    monitor=asyncio.create_task(session.monitor())
    try:
        while True:
            line=await asyncio.to_thread(sys.stdin.buffer.readline)
            if not line:
                break
            try:
                reply=await session.command(json.loads(line))
            except (engine.Problem,firefox_binding.ProfileError) as exc:
                reply={'error':str(exc)}
            except Exception:
                reply={'error':'操作未完成，请检查配置目录权限和 Clash 路由后刷新。'}
            sys.stdout.buffer.write(json.dumps(reply,ensure_ascii=False).encode('utf8')+b'\n')
            sys.stdout.buffer.flush()
    finally:
        monitor.cancel()
        await session.stop()
        await asyncio.gather(monitor,return_exceptions=True)


if __name__=='__main__':
    asyncio.run(main())
