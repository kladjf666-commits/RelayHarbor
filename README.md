# RelayHarbor · 住宅 IP 助手

一个为 macOS / Windows 和 Clash Verge Rev 编写的本地出口切换工具。你在 Clash 中选前置节点，在助手中决定是否再经过住宅代理。Chrome、Edge（Windows）和 Firefox 可以共用一套断网策略。

> Windows 用户可直接查看完整的 [Windows 版使用说明](windows/README.md)。

**已有安装的用户**可直接打开「住宅 IP 助手」，跳到[日常使用](#日常使用)。不要为了切换节点反复运行安装脚本。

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

- **macOS**：图形登录会话、Xcode Command Line Tools 和可用的 `/usr/bin/python3`（3.9 或以上）。可运行 `xcode-select --install` 安装开发工具。
- **Windows**：Windows 10 / 11（自带 .NET Framework 4 编译器 `csc.exe`，无需额外安装 SDK）和可用的 Python 3.9 或以上（加入 PATH）。
- 已安装并启动 Clash Verge Rev，使用 Mihomo 内核。启用混合端口（浏览器入口通过本机控制接口读取实际端口），并启用本机控制接口（macOS 为 Unix 套接字，Windows 为命名管道 `\\.\pipe\verge-mihomo`）。路径见 `control.py`。
- 订阅需要包含一条 `MATCH,组名` 或 `FINAL,组名`，目标需要是订阅中定义的代理组。增强脚本按这个组名识别代理规则，其他独立策略组不会自动接入住宅链路。GLOBAL 需支持选择助手出口，适用于默认的 GLOBAL 组。
- 准备代理商提供的服务器、端口、协议和认证信息。仓库不附带订阅、节点、账号或密码。

## 从源码安装

只在自己的 Mac 用户下运行，不要使用 sudo。先退出已有的住宅 IP 助手。安装会替换 Clash Verge 的全局增强脚本，并重启本用户的后台中转，已有连接可能短暂中断。

```bash
git clone https://github.com/kladjf666-commits/RelayHarbor.git
cd RelayHarbor
./build.sh
./install.sh
```

1. `build.sh` 单独执行时仅编译并本地签名，生成 `build/住宅 IP 助手.app`。安装脚本也会执行编译。
2. 若现有全局脚本与项目不一致，安装器会停止。先比较两个文件，已有自定义逻辑需要手工合并。确认可以替换时执行下面的命令。

   ```bash
   diff -u "$HOME/Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/profiles/Script.js" Script.js
   ./install.sh --replace-script
   ```

3. 记录终端打印的备份目录。安装器会将后台程序复制到用户应用支持目录，并在 `~/Applications` 创建应用链接。请保留本地仓库及其 build 目录。
4. 在 Clash Verge 中重新加载当前订阅，选择「规则」或「全局」模式。在「代理」页选择前置节点。需要其他应用使用 Clash 时，按需启用系统代理或 TUN。
5. 打开 `~/Applications/住宅 IP 助手.app`。首次使用可先保持住宅开关关闭，完成配置后再开启。

### Windows 安装

完整说明、Chrome / Edge / Firefox 适配细节与故障排查请参见 [windows/README.md](windows/README.md)。快速安装（普通用户权限 PowerShell）：

```powershell
git clone https://github.com/kladjf666-commits/RelayHarbor.git
cd RelayHarbor
powershell -ExecutionPolicy Bypass -File .\windows\build.ps1
powershell -ExecutionPolicy Bypass -File .\windows\install.ps1
```

如全局脚本与项目不同，检查差异后加 `-ReplaceScript` 参数覆盖；卸载可运行 `powershell -ExecutionPolicy Bypass -File .\windows\uninstall.ps1`。

## 日常使用

### 添加或更换住宅代理

1. 选择 HTTP、HTTPS 或 SOCKS5。协议以服务商说明为准，端口 443 也可能使用普通 HTTP。
2. 服务器填写域名或 IP，端口单独填写。例如 `proxy.example.com` 和 `8080`。不要粘贴包含密码的完整 URL。
3. 用户名和密码一起填写，免认证时两项都留空。更改服务器、协议、端口或用户名后需重新输入密码。
4. 点击「保存配置」。保存不会自动开启出口。「撤销修改」可恢复上一次保存的内容。
5. 打开「使用住宅 IP」。切换会作用于该策略组后续建立的连接，长连接可能沿用旧出口。切换前置节点或订阅仍在 Clash 中完成，切换订阅后请查看助手显示的实际状态。

窗口关闭后，后台中转和 Clash 仍可继续工作。开关反映本机策略组选择，不能证明远端代理可用。住宅代理本身认证失败不会自动把同一个请求重发到直连线路。

### Chrome 和 Firefox

先用 **⌘Q** 完全退出目标浏览器，再点击对应的「配置并启动」按钮。两款浏览器共用本机 HTTP 入口 `127.0.0.1:18758` 和同一个下拉菜单。切换策略会中断旧的代理连接，请先完成下载或提交表单。

| 断网策略 | Clash 可用 | 本机 Clash 入口不可用 |
| --- | --- | --- |
| 自动直连 | 使用 Clash 当前模式和节点 | 本机控制端点不存在或连接被拒时尝试直连，可能暴露本地 IP |
| 同步断网 | 使用 Clash 当前模式和节点 | 不回退，连接失败 |

新安装默认同步断网，升级保留原选择。两种策略均不再访问第三方网站探测前置节点。Clash 仍在线时，即使节点超时、规则拒绝或住宅认证失败，也不会改走直连。

- **Chrome** 每次完全退出后都从助手启动。启动参数指定本地代理、限制本地解析和非代理 WebRTC UDP。从 Dock 直接启动可能缺少这些参数。
- **Firefox** 会在所选用户目录的 `user.js` 写入带注释的设置块，设置 HTTP/HTTPS 代理、关闭独立 DoH 和 DNS 预取并限制 WebRTC。若出现目录选择框，选择含 `prefs.js` 的实际配置目录，可在 `about:support` 找到。原文件存在时会备份为 `user.js.before-residential-helper`。

同步断网只约束经过该入口的连接，不是系统防火墙。浏览器扩展、其他用户配置、回环地址或单独建立的 UDP 连接可能不受其控制。

## DNS 与规则

助手保留 Clash 的 DNS、fallback、GeoIP、规则顺序及直连策略。若要继续使用特定的国内外 DNS 分流，请在 Clash 中独立配置。助手不根据解析结果再次判断网站地区。浏览器的防预取设置只作用于助手配置的浏览器。

## 本机组件与端口

| 文件或端口 | 用途 |
| --- | --- |
| main.m / windows/MainForm.cs | macOS AppKit / Windows WinForms 界面、保存配置、浏览器启动 |
| Script.js | Clash 全局增强脚本，包装主组出口并增加本机监听器 |
| control.py | 通过本机 Unix 套接字（macOS）或命名管道（Windows）读取或选择住宅出口 |
| gateway.py | 后台中转，安装后名称为 switch.py |
| 动态混合端口 / 18758 | Clash 混合入口 / 浏览器入口 |
| 18760 / 18763 | 订阅主组前置 / 全局前置 |
| 18762 | 住宅中转 |

## 隐私与故障排查

配置位于 `~/Library/Application Support/Firefox Oregon Relay/browser-switch/`（macOS）或 `%APPDATA%\RelayHarbor\browser-switch\`（Windows）。**residential.json 含明文密码**，保存时限制当前用户访问。旧版安装可能从 Clash 配置目录里的 `oregon-private/node.yaml` 读取初始值。不要上传这些文件、订阅、日志或应用支持目录。能访问回环端口的其他本机进程也可能使用代理流量。普通 HTTP 代理认证不提供额外的传输加密。

| 现象 | 处理 |
| --- | --- |
| 开关灰色、提示重载 | 检查规则或全局模式、主策略组、控制套接字以及全局脚本是否生效 |
| 打开住宅出口后出现 502 | 检查前置节点、代理协议、端口、密码、服务商白名单和 HTTPS 证书 |
| 浏览器没有应用策略 | 确认目标浏览器完全退出后从助手启动，检查扩展和 Firefox 用户目录 |
| 登录后中转未启动 | 运行下方命令查看启动项，检查端口占用和 Python 版本 |

```bash
launchctl print "gui/$(id -u)/local.oregon.browser-switch"
/usr/bin/python3 --version
```

## 回退

1. 先关闭住宅出口。退出 Chrome 后从普通图标启动。退出 Firefox，恢复原先的 user.js 或移除标记块，再从设置或 about:config 恢复对应的代理、DNS 和 WebRTC 偏好。
2. 把安装时备份的 Script.js 放回 Clash Verge 的 profiles 目录并重新加载配置。升级回退时同时恢复相应版本的中转文件和启动项。
3. 若不再使用中转，运行以下命令停止服务并移走登录启动项。

   ```bash
   launchctl bootout "gui/$(id -u)/local.oregon.browser-switch"
   mv "$HOME/Library/LaunchAgents/local.oregon.browser-switch.plist" "$HOME/Library/LaunchAgents/local.oregon.browser-switch.plist.disabled"
   ```

4. 确认浏览器和其他应用已恢复原来的网络设置，再移除应用链接和不再需要的本地配置。请单独处理含密码的文件。
