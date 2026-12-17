# ⚠️ Clash 必须使用「规则」模式！

在 **Clash Verge → 首页 → 代理模式** 选择 **规则**。只想让浏览器走住宅 IP 时，关闭助手顶部开关，开启「浏览器独立代理」。需要让其他软件也按住宅规则分流时，再打开顶部开关。

## RelayHarbor · Windows 操作指南

本页介绍 Windows 安装、浏览器接入和后台维护。两个开关的全部组合见[使用说明](../README.md#开关组合)，内部转发方式见[设计架构](../README.md#设计架构)。

## 安装与升级

准备 Windows 10 / 11、系统 .NET Framework 4 编译器 `csc.exe`、可由 `python` 或 `py` 调用的 Python 3.9 及以上版本。先运行 Clash Verge Rev 并加载订阅，确认已启用混合端口、本机命名管道 `\\.\pipe\verge-mihomo*` 和记忆选择 `profile.store-selected: true`。

保存工作并退出浏览器。若助手正在运行，先关独立开关，再关顶部开关，最后退出助手。安装会重启后台。在包含 `windows` 目录和 `control.py` 的仓库根目录打开普通用户 PowerShell，执行以下命令。

```powershell
powershell -ExecutionPolicy Bypass -File .\windows\install.ps1 -DesktopShortcut
```

安装器会编译界面、部署 Python 后台、备份并写入全局脚本、创建开始菜单快捷方式。省略 `-DesktopShortcut` 可跳过桌面快捷方式。单独运行 `windows\build.ps1` 只生成构建产物。

如果全局脚本不同，安装器会停止。先检查差异，保留需要的自定义逻辑。

```powershell
$vergeScript = Join-Path $env:APPDATA 'io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js'
Compare-Object (Get-Content -Encoding UTF8 -LiteralPath $vergeScript) (Get-Content -Encoding UTF8 -LiteralPath .\Script.js)
```

确认可以替换后，再执行带替换参数的安装命令。

```powershell
powershell -ExecutionPolicy Bypass -File .\windows\install.ps1 -ReplaceScript -DesktopShortcut
```

记录安装器输出的备份位置。在 Clash Verge 重新加载本地配置，确认「规则」模式后，从开始菜单打开「住宅 IP 助手」。

## 浏览器设置

1. 在 Clash 原有代理组中选择可用前置，按[快速上手](../README.md#快速上手)保存住宅配置，打开下方独立开关。
2. 首次接入 Edge 或 Chrome 时，先完全退出浏览器，再点击「接入 Edge」或「接入 Chrome」。留意托盘、启动增强和后台进程。助手若提示关闭残留进程，请先保存工作。
3. 在 `edge://version` 或 `chrome://version` 查看命令行，确认含 `--proxy-server=http://127.0.0.1:18758`。按[检查出口](../README.md#检查出口)验证网站实际看到的地址。
4. 同一窗口切换独立开关只需刷新网页。关闭后，已接入窗口继续经过助手，按 Clash 当前配置分流。完全退出后如需继续受开关控制，请再次从助手接入。

Firefox 使用指定的个人配置。接入、恢复偏好和完全解除代理的步骤见[浏览器设置](../README.md#浏览器设置)。

### 如何判断接入状态

「已申请独立代理」表示策略已保存。「已请求启动」表示已向系统发出启动请求。**两者都不能确认当前窗口已经接入。** 从普通图标打开的窗口可能仍走原来的网络路径。

| 界面提示 | 含义和操作 |
| --- | --- |
| 本机入口已监听 | 助手已监听 `127.0.0.1:18758`。按上面的步骤核对浏览器设置。独立代理关闭时，Clash 规则可能允许直连 |
| 等待住宅路由 | 本机入口可用，住宅路由尚未确认。保持 Clash 规则模式，等待同步。独立代理开启时，接入的连接核验失败就会被阻断 |
| 后台未就绪或端口被占用 | 暂停已接入窗口的访问。已运行的浏览器仍可能把请求交给占用端口的程序。检查后台版本及端口归属，解决冲突后重启助手后台 |
| 策略文件缺失或无效 | 助手会阻止三个浏览器的启动操作。重新设置独立开关，确认状态后再接入。旧值 `auto` 和 `strict` 均按独立关闭处理 |

从助手接入 Chrome、Edge 或独立启动 Firefox 都需要本机入口就绪。助手会在关闭残留进程、写入接入设置和启动浏览器前复查。策略有效且独立关闭时，Firefox 可以在入口离线时按原设置启动。

独立开启后，后台逐条核验接入的连接。界面不会发起公网探测。网站看到的出口仍需单独[检查](../README.md#检查出口)。

### 切换和保存

连续操作顶部开关或分流选项时，当前操作结束后只执行最后一次选择。切换超时后，助手会重新查询实际状态。前置名称过长时，将鼠标停在顶部状态文字上可查看全名。

只关闭顶部开关时，独立代理可以继续使用住宅入口。要修改住宅配置，请关闭两个开关，等同步完成且不再显示保留浏览器入口，再保存。助手在写入前会复查状态。写入失败时保留原配置和界面中的修改。

## 本机文件与后台

- 已安装的程序在 `%APPDATA%\RelayHarbor\住宅 IP 助手.exe`。
- 后台和控制器在 `%APPDATA%\RelayHarbor\browser-switch\`。安装后的 `switch.py` 对应仓库内的 `gateway.py`。
- `gateway.lock` 由后台持锁，进程退出或崩溃后系统释放锁。仅有文件或端口在监听都不能证明助手就绪。升级时请同时更新界面和后台，旧后台无法报告入口状态。
- 运行目录包含住宅密码、本机入口认证信息和个人配置路径。不要上传该目录、订阅、备份或未打码的截图。

## 故障排查

以下命令只读。后台优先使用当前用户的计划任务，注册受限时使用登录启动项。通常只需其中一种存在。

```powershell
Get-ScheduledTask -TaskName RelayHarbor-BrowserSwitch -ErrorAction SilentlyContinue
Get-ItemProperty -Path HKCU:\Software\Microsoft\Windows\CurrentVersion\Run -Name RelayHarborBrowserSwitch -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 18758 -State Listen -ErrorAction SilentlyContinue
Get-Content -LiteralPath "$env:APPDATA\RelayHarbor\browser-switch\python.path"
```

| 观察到的现象 | 检查方向 |
| --- | --- |
| `18758` 没有监听进程 | 检查计划任务或登录启动项、解释器路径和后台文件是否齐全 |
| `18758` 被占用 | 用上面命令返回的 `OwningProcess` 在任务管理器中核对进程。确认归属前不要向端口发送测试请求 |
| 端口在监听，开关不起作用 | 检查实际浏览器进程的启动参数、Firefox 配置目录和代理扩展。端口在监听不能证明当前浏览器已经接入 |
| 接入后出现 502 | 检查 Clash 规则模式、控制接口、住宅认证和前置可达性。独立保护核验失败时会拒绝转发 |
| 关闭独立保护后依旧无法联网 | 当前窗口仍依赖助手与 Clash。检查混合端口，或按[恢复浏览器设置](../README.md#恢复浏览器设置)完全解除接入 |

## 离线回归

在仓库根目录用本机已有的 Python、Node.js 和 .NET Framework 编译器运行。最后一项仅在 `MIHOMO_BIN` 指向可离线运行的本地内核时执行。

```powershell
python -B -m unittest discover -s tests
node tests/rules.js
& .\windows\build.ps1
if ($env:MIHOMO_BIN -and (Test-Path -LiteralPath $env:MIHOMO_BIN -PathType Leaf)) {
    python -B tests/loopback.py "$env:MIHOMO_BIN"
}
```

Windows 测试用临时目录、隐藏窗体和模拟控制器检查端口冲突、后台退出、启动条件、连续操作和保存失败。回环测试用独立内核和固定本机节点检查路由。测试不会启动真实浏览器或验证公网出口。构建只生成 `build\住宅 IP 助手.exe`，不会升级已安装的程序。

## 卸载与回退

1. 退出浏览器，关闭独立开关，再关闭顶部开关。按[恢复浏览器设置](../README.md#恢复浏览器设置)核对 Firefox 配置后退出助手。
2. 在仓库根目录运行卸载命令，停止后台并移除自启动、快捷方式和已安装的 EXE。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\windows\uninstall.ps1
   ```

3. 卸载不会自动恢复 Clash 全局脚本。如有需要，用核对过的备份替换 `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js`，然后重新加载本地配置。
4. 确认应用联网正常后，再决定如何处理 `%APPDATA%\RelayHarbor\` 内保留的配置、密码和备份。
