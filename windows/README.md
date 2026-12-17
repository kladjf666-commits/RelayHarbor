# RelayHarbor · 住宅 IP 助手（Windows 版）

一个为 Windows 和 Clash Verge Rev 编写的本地出口切换工具。你在 Clash 中选前置节点，在助手中决定是否再经过住宅代理。Chrome、Edge 和 Firefox 可以共用一套断网策略。

**已有安装的用户**可直接从开始菜单打开「住宅 IP 助手」，跳到[日常使用](#日常使用)。不要为了切换节点反复运行安装脚本。

## 流量如何走

Clash 决定哪些连接直连、拦截或交给代理。RelayHarbor 只切换代理出口，不切换 Clash 的模式，不打开系统代理或 TUN。macOS 和 Windows 共用 control.py。

| Clash 的选择 | 住宅出口关闭 | 住宅出口开启 |
| --- | --- | --- |
| 规则模式，命中主代理组 | 该组原节点 | 该组原节点 → 住宅代理 |
| 规则模式，命中 DIRECT / REJECT | 直连 / 拦截 | 直连 / 拦截 |
| 规则模式，命中其他独立策略组 | 保留原选择 | 保留原选择 |
| 全局模式，Clash 接管的 TCP | GLOBAL 当前选择 | 全局前置 → 住宅代理 |
| 直连模式 | 由 Clash 直连 | 暂停住宅出口，开关不可操作 |

例如，订阅把国内站点分给 DIRECT、海外站点分给主组时，规则模式只改变海外站点的出口；全局模式连国内站点也经过住宅代理。地理分类来自订阅。住宅中转只支持 TCP，不承诺 UDP、QUIC 或未被 Clash 接管的流量使用住宅 IP。

**节点选择和恢复**

1. 先在 Clash 选好订阅的主代理组及 GLOBAL 节点，再开启住宅出口。助手同时准备两条路径，切换规则和全局模式时无需再次开启。
2. 开启后，规则前置跟随原主组，全局前置可在 Clash 的「住宅助手 · 全局前置」中调整。若原 GLOBAL 为 DIRECT 或 REJECT，住宅开启期间使用主组作为前置。直接把 GLOBAL 指向其他节点会绕过全局住宅链路，助手据实显示全局状态。
3. 关闭开关时恢复主组及此前保留的全局选择。如果你已手动改选 GLOBAL，助手保留你的新选择。**关闭窗口只退出界面**，要停用住宅出口请先关掉开关。切换只影响新连接。

**升级**：请同时更新全局脚本、后台中转和桌面程序，然后重载 Clash 订阅。Windows 安装器会记录 Python 解释器路径，不能单独替换 exe。旧版硬编码的 DNS 和 GeoSite 补充规则不再自动添加。

## 安装前检查

- Windows 10 / 11（系统自带 `.NET Framework 4` C# 编译器 `csc.exe`，无需额外安装 Visual Studio 或 .NET SDK）。
- 已安装 Python 3.9 或以上（确保 `python` 或 `py` 可在命令行调用，且包含 `pythonw.exe`）。
- 已安装并启动 Clash Verge Rev，使用 Mihomo 内核。启用混合端口（浏览器入口通过本机控制接口读取实际端口），并启用本机 Windows 命名管道 `\\.\pipe\verge-mihomo*`（Clash Verge Rev 2.x 默认启用，含服务模式 `verge-mihomo-production-*` 与 sidecar 模式）。
- 订阅需要包含一条 `MATCH,组名` 或 `FINAL,组名`，目标需要是订阅中定义的代理组。增强脚本按这个组名识别代理规则，其他独立策略组不会自动接入住宅链路。GLOBAL 需支持选择助手出口，适用于默认的 GLOBAL 组。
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
4. 在 Clash Verge 中重新加载当前订阅，选择「规则」或「全局」模式。在「代理」页选择前置节点。需要其他应用使用 Clash 时，按需启用系统代理或 TUN。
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

| 断网策略 | Clash 可用 | 本机 Clash 入口不可用 |
| --- | --- | --- |
| 自动直连 | 使用 Clash 当前模式和节点 | 本机控制端点不存在或连接被拒时尝试直连，可能暴露本地 IP |
| 同步断网 | 使用 Clash 当前模式和节点 | 不回退，连接失败 |

新安装默认同步断网，升级保留原选择。两种策略均不再访问第三方网站探测前置节点。Clash 仍在线时，即使节点超时、规则拒绝或住宅认证失败，也不会改走直连。

- **Chrome** 每次完全退出后都从助手启动。启动参数指定本地代理、限制本地解析和非代理 WebRTC UDP。从桌面图标或任务栏直接启动会缺少这些参数。如提示仍在运行，请检查任务栏托盘图标或在 Chrome 设置中关闭「关闭 Google Chrome 后继续运行后台应用」。
- **Edge** 同样基于 Chromium，每次完全退出后都从助手启动，使用与 Chrome 相同的本地代理、DNS 解析限制与 WebRTC UDP 限制参数。Windows 上的 Edge 默认开启「启动增强」与后台扩展进程，若提示仍在运行，请在 Edge 设置 →「系统和性能」中关闭「启动增强」及「在 Microsoft Edge 关闭后继续运行后台扩展和应用」，或从任务管理器结束残留的 `msedge.exe` 后再启动。
- **Firefox** 会在所选用户目录（位于 `%APPDATA%\Mozilla\Firefox\Profiles\`）的 `user.js` 写入带注释的设置块，设置 HTTP/HTTPS 代理、关闭独立 DoH 和 DNS 预取并限制 WebRTC。若出现目录选择框，选择含 `prefs.js` 的实际配置目录，可在 `about:support` 的「配置文件夹」找到。原文件存在时会备份为 `user.js.before-residential-helper`。

同步断网只约束经过该入口的连接，不是系统防火墙。浏览器扩展、其他用户配置、回环地址或单独建立的 UDP 连接可能不受其控制。

## DNS 与规则

助手保留 Clash 的 DNS、fallback、GeoIP、规则顺序及直连策略。若要继续使用特定的国内外 DNS 分流，请在 Clash 中独立配置。助手不根据解析结果再次判断网站地区。浏览器的防预取设置只作用于助手配置的浏览器。

## 本机组件与端口

| 文件、管道或端口 | 用途 |
| --- | --- |
| `windows/MainForm.cs` | 原生 WinForms 界面、保存配置、Chrome / Edge / Firefox 启动 |
| `Script.js` | Clash 全局增强脚本，包装主组出口并增加本机监听器 |
| `control.py` | 通过命名管道读取或选择住宅出口（界面和后台共用） |
| `gateway.py` | 后台中转，安装后名称为 `switch.py`（由 `pythonw.exe` 无窗口运行） |
| `\\.\pipe\verge-mihomo*` | Clash Verge Rev 本机 Mihomo 控制命名管道（自动发现） |
| 动态混合端口 / 18758 | Clash 混合入口 / 浏览器入口 |
| 18760 / 18763 | 订阅主组前置 / 全局前置 |
| 18762 | 住宅中转 |

## 隐私与故障排查

配置位于 `%APPDATA%\RelayHarbor\browser-switch\`。**`residential.json` 含明文密码**，安装器和界面程序保存时会通过 NTFS ACL 限制仅当前 Windows 用户可访问。旧版迁移可能从 Clash 配置目录里的 `oregon-private\node.yaml` 读取初始值。不要上传这些文件、订阅、日志或配置目录。能访问本机回环端口的其他本机进程也可能使用代理流量。普通 HTTP 代理认证不提供额外的传输加密。

| 现象 | 处理 |
| --- | --- |
| 开关灰色、提示重载 | 检查 Clash Verge 是否处于规则或全局模式、主策略组是否存在、命名管道是否就绪以及全局脚本是否已生效 |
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
