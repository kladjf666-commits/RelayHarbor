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

## 本机文件与后台

- 已安装的程序在 `%APPDATA%\RelayHarbor\住宅 IP 助手.exe`。
- 后台和控制器在 `%APPDATA%\RelayHarbor\browser-switch\`。安装后的 `switch.py` 对应仓库内的 `gateway.py`。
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
| 端口在监听，开关不起作用 | 检查实际浏览器进程的启动参数、Firefox 配置目录和代理扩展。端口在监听不能证明当前浏览器已经接入 |
| 接入后出现 502 | 检查 Clash 规则模式、控制接口、住宅认证和前置可达性。独立保护核验失败时会拒绝转发 |
| 关闭独立保护后依旧无法联网 | 当前窗口仍依赖助手与 Clash。检查混合端口，或按[恢复浏览器设置](../README.md#恢复浏览器设置)完全解除接入 |

## 卸载与回退

1. 退出浏览器，关闭独立开关，再关闭顶部开关。按[恢复浏览器设置](../README.md#恢复浏览器设置)核对 Firefox 配置后退出助手。
2. 在仓库根目录运行卸载命令，停止后台并移除自启动、快捷方式和已安装的 EXE。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\windows\uninstall.ps1
   ```

3. 卸载不会自动恢复 Clash 全局脚本。如有需要，用核对过的备份替换 `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js`，然后重新加载本地配置。
4. 确认应用联网正常后，再决定如何处理 `%APPDATA%\RelayHarbor\` 内保留的配置、密码和备份。
