# RelayHarbor · 住宅 IP 助手（Windows 版）

一个为 Windows 和 Clash Verge Rev 编写的本地出口切换工具。你在 Clash 中选前置节点，在助手中决定是否再经过住宅代理。Chrome、Edge 和 Firefox 可以共用一套断网策略。

**已有安装的用户**可直接从开始菜单打开「住宅 IP 助手」，跳到[日常使用](#日常使用)。不要为了切换节点反复运行安装脚本。

## 流量如何走

下表假设订阅的主策略组已选中一个可用前置节点。支持 Clash 的**规则**与**全局**两种模式：

| 模式与请求 | 住宅出口关闭 | 住宅出口开启 |
| --- | --- | --- |
| 规则模式 · 命中主代理组的 TCP 请求 | 前置节点 → 网站 | 前置节点 → 住宅代理 → 网站 |
| 规则模式 · 命中 DIRECT 的请求 | 直连 | 直连 |
| 规则模式 · 命中 REJECT 的请求 | 拦截 | 拦截 |
| **全局模式 · 所有经 Clash 的 TCP 请求** | 前置节点 → 网站 | 前置节点 → 住宅代理 → 网站 |
| 浏览器专用模式的网页请求 | 遵循 Clash 当前模式（规则 / 全局） | 遵循 Clash 当前模式（规则 / 全局） |

助手只影响 Clash 接管的连接和显式配置到本地浏览器端口的请求。它不会自动开启系统代理或 TUN，也不接管其他软件自己的网络隧道。住宅出口仅支持 TCP。代理不支持 UDP 时，脚本会用后续拒绝规则防止相应流量继续匹配到直连。

## 安装前检查

- Windows 10 / 11（系统自带 `.NET Framework 4` C# 编译器 `csc.exe`，无需额外安装 Visual Studio 或 .NET SDK）。
- 已安装 Python 3.9 或以上（确保 `python` 或 `py` 可在命令行调用，且包含 `pythonw.exe`）。
- 已安装并启动 Clash Verge Rev，使用 Mihomo 内核。混合端口应为 **7897**，并启用本机 Windows 命名管道 `\\.\pipe\verge-mihomo*`（Clash Verge Rev 2.x 默认启用，含服务模式 `verge-mihomo-production-*` 与 sidecar 模式）。
- 订阅需要包含一条 `MATCH,组名` 或 `FINAL,组名`，对应组的类型为 `select`。增强脚本按这个组名识别代理规则，其他独立策略组不会自动接入住宅链路。需要可用的 GeoSite 数据库。
- 准备代理商提供的服务器、端口、协议和认证信息。仓库不附带订阅、节点、账号或密码。

## 从源码安装

在**普通用户权限**的 PowerShell 中运行，不要使用管理员身份。先退出已有的住宅 IP 助手。安装会替换 Clash Verge 的全局增强脚本，并重启本用户的后台中转，已有连接可能短暂中断。

```powershell
git clone https://github.com/kladjf666-commits/RelayHarbor.git
cd RelayHarbor
powershell -ExecutionPolicy Bypass -File .\windows\build.ps1
powershell -ExecutionPolicy Bypass -File .\windows\install.ps1
```

1. `windows\build.ps1` 单独执行时仅编译界面程序，生成 `build\住宅 IP 助手.exe`。安装脚本也会自动执行编译。
2. 若现有全局脚本 `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js` 与项目不一致，安装器会停止。先比较两个文件，已有自定义逻辑需要手工合并。确认可以替换时执行下面的命令：

   ```powershell
   fc /u "$env:APPDATA\io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js" .\Script.js
   powershell -ExecutionPolicy Bypass -File .\windows\install.ps1 -ReplaceScript
   ```

3. 记录终端打印的备份目录（位于 `%APPDATA%\RelayHarbor\browser-switch\backup.<时间>`）。安装器会将后台中转复制到 `%APPDATA%\RelayHarbor\browser-switch\`，将可执行文件复制到 `%APPDATA%\RelayHarbor\住宅 IP 助手.exe`，注册当前用户登录自启动，并在开始菜单创建「住宅 IP 助手」快捷方式。
4. 在 Clash Verge 中重新加载当前订阅，选择「规则」模式。在「代理」页选择前置节点。需要其他应用使用 Clash 时，按需启用系统代理或 TUN。
5. 从开始菜单打开「住宅 IP 助手」（或直接运行 `%APPDATA%\RelayHarbor\住宅 IP 助手.exe`）。首次使用可先保持住宅开关关闭，完成配置后再开启。

## 日常使用

### 添加或更换住宅代理

1. 选择 HTTP、HTTPS 或 SOCKS5。协议以服务商说明为准，端口 443 也可能使用普通 HTTP。
2. 服务器填写域名或 IP，端口单独填写。例如 `proxy.example.com` 和 `8080`。不要粘贴包含密码的完整 URL。
3. 用户名和密码一起填写，免认证时两项都留空。更改服务器、协议、端口或用户名后需重新输入密码。
4. 点击「保存配置」。保存不会自动开启出口。「撤销修改」可恢复上一次保存的内容。
5. 打开「使用住宅 IP」。切换会作用于该策略组后续建立的连接，长连接可能沿用旧出口。切换前置节点或订阅仍在 Clash 中完成，切换订阅后请查看助手显示的实际状态。

窗口关闭后，后台中转和 Clash 仍可继续工作。开关反映本机策略组选择，不能证明远端代理可用。住宅代理本身认证失败不会自动把同一个请求重发到直连线路。

### Chrome、Edge 和 Firefox

先**完全退出**目标浏览器（包括任务栏右下角系统托盘中的后台进程），再点击对应的「配置并启动」按钮。如果检测到浏览器仍在运行，助手会弹窗询问是否自动关闭残留进程并重新启动，确认即可一键处理。三款浏览器共用本机 HTTP 入口 `127.0.0.1:18758` 和同一个断网策略下拉菜单。切换策略会中断旧的代理连接，请先完成下载或提交表单。

| 断网策略 | 正常工作时 | 前置或 Clash 不可用时 |
| --- | --- | --- |
| 自动直连 | 按 Clash 当前模式（规则 / 全局）分流 | 自动回退直连，网站可能看到本地公网 IP |
| 同步断网 | 按 Clash 当前模式（规则 / 全局）分流 | 不回退到直连，代理流量超时或返回 502 |

新安装默认同步断网，升级保留原选择。自动直连模式会按需通过前置节点向 Apple 和 Cloudflare 做 TLS 握手判断可达性，结果短时缓存。两个目标同时不可达可能导致误判。如果不希望暴露本地出口，请选择同步断网。

- **Chrome** 每次完全退出后都从助手启动。启动参数指定本地代理、限制本地解析和非代理 WebRTC UDP。从桌面图标或任务栏直接启动会缺少这些参数。如提示仍在运行，请检查任务栏托盘图标或在 Chrome 设置中关闭「关闭 Google Chrome 后继续运行后台应用」。
- **Edge** 同样基于 Chromium，每次完全退出后都从助手启动，使用与 Chrome 相同的本地代理、DNS 解析限制与 WebRTC UDP 限制参数。Windows 上的 Edge 默认开启「启动增强」与后台扩展进程，若提示仍在运行，请在 Edge 设置 →「系统和性能」中关闭「启动增强」及「在 Microsoft Edge 关闭后继续运行后台扩展和应用」，或从任务管理器结束残留的 `msedge.exe` 后再启动。
- **Firefox** 会在所选用户目录（位于 `%APPDATA%\Mozilla\Firefox\Profiles\`）的 `user.js` 写入带注释的设置块，设置 HTTP/HTTPS 代理、关闭独立 DoH 和 DNS 预取并限制 WebRTC。若出现目录选择框，选择含 `prefs.js` 的实际配置目录，可在 `about:support` 的「配置文件夹」找到。原文件存在时会备份为 `user.js.before-residential-helper`。

同步断网只约束经过该入口的连接，不是系统防火墙。浏览器扩展、其他用户配置、回环地址或单独建立的 UDP 连接可能不受其控制。

## DNS 分流

- 国内域名按 GeoSite CN 和 `.cn` 分类，使用直连的阿里 DNS over HTTPS。节点域名单独解析，避免建立代理前先依赖代理自身。
- 其他域名默认使用 Cloudflare 和 Google 的加密 DNS，绑定「住宅助手 · 规则出口」。关闭住宅出口时跟随前置，开启时经过住宅代理。局域网名称使用系统解析。
- 原订阅混合 fallback 列表会被清空。DNS 缓存、已有连接和浏览器自身的解析方式可能影响观察结果。国内直连与国外代理同时存在时，多出口检测可能显示多个 IP。

## 本机组件与端口

| 文件、管道或端口 | 用途 |
| --- | --- |
| `windows/MainForm.cs` | 原生 WinForms 界面、保存配置、Chrome / Edge / Firefox 启动 |
| `Script.js` | Clash 全局增强脚本，生成规则、DNS 和本机监听器 |
| `control.py` | 通过命名管道读取或选择住宅出口（供后台中转调用） |
| `gateway.py` | 后台中转，安装后名称为 `switch.py`（由 `pythonw.exe` 无窗口运行） |
| `\\.\pipe\verge-mihomo*` | Clash Verge Rev 本机 Mihomo 控制命名管道（自动发现） |
| 7897 / 18758 | Clash 混合入口 / 浏览器入口 |
| 18760 / 18761 | 固定前置入口 / 断网直连入口 |
| 18762 / 18763 | 住宅中转 / 浏览器同步断网入口 |

## 隐私与故障排查

配置位于 `%APPDATA%\RelayHarbor\browser-switch\`。**`residential.json` 含明文密码**，安装器和界面程序保存时会通过 NTFS ACL 限制仅当前 Windows 用户可访问。旧版迁移可能从 Clash 配置目录里的 `oregon-private\node.yaml` 读取初始值。不要上传这些文件、订阅、日志或配置目录。能访问本机回环端口的其他本机进程也可能使用代理流量。普通 HTTP 代理认证不提供额外的传输加密。

| 现象 | 处理 |
| --- | --- |
| 开关灰色、提示重载 | 检查 Clash Verge 是否处于规则模式、主策略组是否为 `select`、命名管道是否就绪以及全局脚本是否已生效 |
| 打开住宅出口后出现 502 | 检查前置节点、代理协议、端口、密码、服务商白名单和 HTTPS 证书 |
| 浏览器提示仍在运行 | 在系统托盘退出浏览器，关闭 Chrome/Edge 的后台运行或启动增强设置，或在任务管理器结束残留进程 |
| 浏览器没有应用策略 | 确认 Chrome/Edge 从助手启动；Firefox 确认选择了 `about:support` 中对应的配置目录，并检查代理类扩展 |
| 登录后中转未启动 | 运行下方命令检查计划任务、启动项、端口监听和 Python 版本 |

```powershell
Get-ScheduledTask -TaskName RelayHarbor-BrowserSwitch
Get-ItemProperty -Path HKCU:\Software\Microsoft\Windows\CurrentVersion\Run -Name RelayHarborBrowserSwitch -ErrorAction SilentlyContinue
netstat -ano | Select-String "18758|18762"
python --version
```

## 卸载与回退

1. 先在助手中关闭住宅出口。退出 Chrome / Edge 后改回普通图标启动。退出 Firefox，恢复原先的 `user.js`（可从 `user.js.before-residential-helper` 还原）或移除 `// BEGIN ResidentialHelper managed proxy` 标记块，再从设置或 `about:config` 恢复对应的代理、DNS 和 WebRTC 偏好。
2. 运行卸载脚本停止后台中转，并移除计划任务、自启动项与开始菜单快捷方式：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\windows\uninstall.ps1
   ```

3. 把安装时备份的 `Script.js`（位于 `%APPDATA%\RelayHarbor\browser-switch\backup.<时间>\Script.js`）放回 `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js`，并在 Clash Verge 中重新加载配置。
4. 确认浏览器和其他应用已恢复原来的网络设置，再删除 `%APPDATA%\RelayHarbor\` 目录（含 `residential.json` 密码文件）。
