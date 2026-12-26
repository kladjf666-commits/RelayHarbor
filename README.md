<p align="center">
  <a name="guide-top"></a>
  <img src="assets/RelayHarbor-Beacon.png" width="80" height="80" alt="RelayHarbor 灯塔图标">
</p>

<h1 align="center">RelayHarbor</h1>

<p align="center">
  <strong>用订阅节点上网，按需接入住宅 IP，查看每条线路的出口和延迟。</strong><br>
  Windows · Android · macOS
</p>

<p align="center">
  <a href="https://kladjf666-commits.github.io/RelayHarbor/"><strong>AI 工具联网指南 · 为什么需要静态 IP？ ↗</strong></a><br>
  在交互演示里切换前置节点，对比 ChatGPT、Claude 和 Gemini 看到的出口 IP。
</p>

<p align="center">
  <a href="#下载与安装">下载与安装</a>　·　<a href="#第一次连接">第一次连接</a>　·　<a href="#接入住宅-ip">住宅 IP</a>　·　<a href="#应用分流">应用分流</a>　·　<a href="#常见问题">常见问题</a>
</p>

![RelayHarbor 首页。系统代理已连接，选中东京 02，住宅出口位于洛杉矶。下方分别显示两段延迟和四个网站的测试结果。](assets/guide/home.png)

**选了东京节点，为什么网站看到的 IP 在洛杉矶？** 图中这次请求先经过「东京 02」，再从洛杉矶的住宅代理访问查询网站。东京是**前置节点**，洛杉矶是**出口**。如果只需要普通代理，导入订阅、选好节点就可以连接，住宅配置可以留空。

*桌面截图来自 Windows 1.2.1，使用示例节点、地址和测速数据。*

## 下载与安装

三个平台都能独立运行，无需另装 Clash。请自备可信的订阅链接或配置文件。需要住宅出口时，还要准备住宅代理服务商提供的连接信息。

| 设备 | 下载正式版 | 安装 |
| --- | --- | --- |
| Windows x64 | [1.2.4 · ZIP](https://github.com/kladjf666-commits/RelayHarbor/releases/download/windows-1.2.4/RelayHarbor-1.2.4-Windows-x64.zip) | 完整解压到独立文件夹，双击 `RelayHarbor.exe`。请保留同目录下的组件。 |
| Android 10 及以上 | [1.1.1 · ARM64 手机](https://github.com/kladjf666-commits/RelayHarbor/releases/download/android-1.1.1/RelayHarbor-1.1.1-arm64-v8a.apk) · [x86_64 模拟器](https://github.com/kladjf666-commits/RelayHarbor/releases/download/android-1.1.1/RelayHarbor-1.1.1-x86_64.apk) | 安装对应的 APK。升级时直接覆盖安装，卸载会清除加密设置。 |
| macOS 13 及以上 · Apple Silicon | [Mac 1.0.5 · ZIP](https://github.com/kladjf666-commits/RelayHarbor/releases/download/mac-1.0.5/RelayHarbor-1.0.5-macOS-arm64.zip) | 需安装 Apple 命令行工具。核对[校验值](macos/docs/validation-1.0.5.md)后解压，在原位置替换应用。此版采用本地签名，未经 Apple 公证，详见 [Mac 安装说明](macos/README.md)。 |

[所有发行包和校验值](https://github.com/kladjf666-commits/RelayHarbor/releases) · [从旧版本升级](#升级与退出) · [自动联网说明](#自动化与隐私)

## 第一次连接

先保持住宅关闭，用一个固定节点打开你平时要用的网站。这样以后叠加住宅线路时，就有了能直接对照的结果。

### 1. 导入订阅

在「订阅」粘贴 HTTPS 链接，点「导入」。已有 YAML 配置时，选「本地文件」。可以保存多份订阅，带 **✓ 当前订阅** 的卡片决定了接下来能选哪些节点。用量和到期时间来自服务商。

![订阅页。远航是当前订阅，旁边还有备用的海岸网络和本地 YAML。](assets/guide/subscriptions.png)

### 2. 选一个具体节点

打开「节点」，在左侧选可手动切换的策略组，右侧点一个具体节点，例如 **东京 02**。点星标可以收藏。自动组由内核选路，想固定线路时请用手动组。

![节点页。左侧是手动组和自动组，右侧蓝框表示选中了东京 02，彩色数字是延迟。](assets/guide/nodes.png)

延迟越低，测试请求往返越快。它不能预测下载带宽或某个网站能否访问。「未测速」表示还没有结果。订阅中有时会混入「剩余流量」「套餐到期」等信息行，即使旁边有延迟，也建议选有明确线路名称的节点。

### 3. 让应用使用这条线路

回到首页，先用「规则」模式。**接管方式**决定哪些请求会进入 RelayHarbor，**分流规则**决定收到请求后走哪条线路。

| 你想做什么 | 怎么选 | 接下来做什么 |
| --- | --- | --- |
| 让浏览器和跟随系统设置的应用使用代理 | **系统代理** | 打开连接开关。Windows 自 1.2.2 起默认选择系统代理，并记住后续选择。已有其他代理或 PAC 时，先核对替换提示。 |
| 只让自己指定的软件接入 | **手动代理** | 连接后点「复制地址」，把首页显示的地址和端口填进该软件的 HTTP 或 SOCKS5 设置。 |
| 接入忽略系统代理的桌面应用 | **TUN** | 先关闭冲突的代理或 VPN，再连接并按系统提示授权。使用应用分流或 Firefox 独立绑定时，请选系统代理。 |
| 在 Android 手机上接入 | **连接 VPN** | 在首页选择策略组和节点，点「连接 VPN」并确认系统授权。同一用户下已有 VPN 会被替换。 |

普通模式下，「规则」按订阅决定直连、代理或拒绝。「全局」适合让接管的公网请求统一走所选节点。「直连」让请求从原网络发出。

Windows 的 TUN 和订阅规则由同一个 Mihomo 处理。首次从普通连接切入 TUN 需要授权并短暂重连。Windows 保留系统 DNS，部分查询可能沿用原网络。Mac 的系统代理和 TUN 共用按需启动的网络助手。首次安装或更新助手时需管理员授权。Mac 进出 TUN 会重启内核，默认接管 DNS，详见 [Mac 接管与恢复](macos/README.md#系统代理和-tun)。

### 4. 在目标应用里确认

看到「已连接」后，用**实际要用的浏览器或应用**打开目标网站。若需要核对公网 IP，在同一浏览器里查看出口，并记下结果。普通代理到这里就设置好了。

<details>
<summary><strong>Android 操作对照</strong> · 在哪里选节点、看地图和切换应用策略</summary>

在「订阅」选中来源，回首页点策略组名称切组，点节点名称搜索或测速。连接后展开「出口 IP」查看前后对比。首页「住宅 IP」支持添加、编辑和切换多份配置，前置始终跟随当前节点。按应用分流在「应用」，自动化与诊断在「工具」。

<p align="center">
  <img src="android/docs/screenshots/speed-1.0.png" width="32%" alt="Android 1.0 首页的节点与住宅测速">
  <img src="android/docs/screenshots/map-1.0.png" width="32%" alt="Android 1.0 出口地图和住宅模式">
  <img src="android/docs/screenshots/homes-1.1.0.png" width="32%" alt="Android 1.1.0 住宅 IP 配置列表">
</p>

前两张图为 Android 1.0，第三张为 1.1.0 的住宅配置列表。[查看 Android 使用说明](android/README.md)

</details>

## 接入住宅 IP

沿用刚才测通的节点。假设服务商提供的是 HTTP 入口 `192.0.2.31:1080`，通过这条住宅线路访问网站时，请求依次经过 **应用 → 东京 02 → 住宅代理 → 网站**。

1. Windows 打开「住宅 IP → 新增配置」，其他平台打开住宅配置编辑页。
2. 按服务商说明选择 HTTP、HTTPS 或 SOCKS5。服务器栏只填域名或 IP，端口单独填。需要认证时填入账号密码，换入口或用户名后重新输入密码。
3. 保存并点「开启住宅」，再按下面的表选择模式。示例地址仅供说明，请换成自己的入口。

**Windows 1.2.4 支持多个住宅代理。** 原配置自动保留。给不同出口命名后，点对应行的「切换」即可让新连接使用该出口。新增配置不会替换当前出口。每次使用一份配置，前置节点和应用分流策略保持不变。[管理多个住宅出口](windows/README.md#管理多个住宅出口)

<p align="center"><img src="assets/guide/editor.png" width="620" alt="Windows 住宅代理配置。示例选择 HTTP 和 Xray，服务器与端口分开填写。"></p>

**访问 HTTPS 网站也可以使用 HTTP 代理。** 这里选的是住宅入口的协议。只有服务商明确提供支持 TLS 的 HTTPS 入口时，才选 HTTPS。Windows 新建 HTTP 配置默认使用 Xray，已有配置保留原选择。Windows 的 HTTPS 和 SOCKS5 住宅、Android 的住宅连接以及 Mac 的 TUN 均使用 Mihomo。

| 模式 | 默认怎样处理请求 | 什么时候用 |
| --- | --- | --- |
| 住宅规则 | 保留订阅里的直连和拒绝规则，需要代理的请求经前置节点转到住宅出口。 | 日常使用，保留已有分流。 |
| 住宅全局 | 保留本机和私网例外，其余流量只放行经住宅出口的 TCP。 | 想让接管范围内的公网 TCP 统一使用住宅出口，或排查规则差异。 |

### 怎么看住宅是否生效

回到[首页示例](#guide-top)，对照这三处读数。

| 看哪里 | 图中的结果 | 能确认什么 |
| --- | --- | --- |
| 线路延迟 | 前置 **215 ms**，住宅全程 **283 ms** | 前者测订阅节点，后者还经过住宅代理。Windows 1.2.2 将「住宅全程」改名为「住宅测速」，显示访问 Cloudflare 204 的内核测速值。各网站耗时见「平台连通性」。 |
| 出口 IP 与地图 | 连接前在上海，上次出口在香港，本次住宅出口在洛杉矶 | 「连接前」记录原网络，「切换前」记录上一条线路。节点城市根据名称估算，出口位置来自 IP 查询。 |
| 平台连通性 | ChatGPT 返回 200，Claude 返回 403 | 网站对本次测试的回应。浏览器登录、页面加载和长连接仍需单独验证。 |

**IP 查询只代表这一次请求。** 如果查询站点命中直连规则，看到的可能仍是原出口。地图只显示「查询出口」时，客户端尚未确认这个请求经过当前住宅链路。请再用目标应用验证。

## 应用分流

例如，想让设计软件固定用住宅，笔记软件照常按订阅分流。桌面端选「系统代理」，在「应用分流」分别给两个程序保存策略。Windows 可点「读取应用」或「选择 EXE」，Mac 请断开后设置再重连。Android 在「应用」里按名称或包名搜索。

| 图中程序 | 策略 | 开启住宅时 | 关闭住宅、代理仍连接时 |
| --- | --- | --- | --- |
| `Design.exe` | 仅住宅 IP | 走住宅出口 | 阻断已识别的请求 |
| `Notes.exe` | 原订阅规则 | 遵循原订阅 | 继续遵循原订阅 |

<details>
<summary>查看 Windows 应用分流示例和 Firefox 设置</summary>

![应用分流页。Design.exe 使用仅住宅 IP，Notes.exe 使用原订阅规则。](assets/guide/applications.png)

选中已配置的程序，点「恢复默认」即可让它重新跟随首页模式。Firefox 支持按个人配置绑定。先完全退出 Firefox，再选择含 `prefs.js` 的配置目录。

</details>

> [!IMPORTANT]
> 「仅住宅 IP」只约束 RelayHarbor 接收到并识别的流量。应用绕过代理、改用其他进程联网，或整个代理断开时，流量仍可能直接发出。切换接管方式、断开或更新前，请先退出不能直连的应用。

## 自动化与隐私

Windows 打开「设置 → 自动化」，Android 打开「工具」，Mac 打开「设置」。如果希望固定使用某条线路，可以保持自动切换关闭。

| 功能 | 何时执行 | 需要知道的事 |
| --- | --- | --- |
| 自动测速 | 在首页或节点页更新延迟 | 会产生真实网络请求。Windows 用颜色标出快慢，可手动重测。 |
| 出口 IP 对比 | 连接前后、切换线路时 | 默认开启。连接前的查询会让 IPinfo 看到原网络公网 IP。Windows 连接后如遇 IPinfo 限流，会通过本机代理改查 ipwho.is。查询站能看到该请求的出口 IP。 |
| 节点失效时自动切换 | 开启后定期检查前置，连续失败才换节点 | 默认关闭。单个网站拒绝请求或住宅认证失败，不能据此判定前置失效。 |
| 全部节点失效时切换订阅 | 开启上一项，再单独启用此项 | 请先保存备用订阅。当前订阅找不到可用节点并复测失败后，才尝试备用订阅。 |

<details>
<summary>查看 Windows 自动化开关、定时刷新与软件更新的位置</summary>

![Windows 设置页。自动测速和出口对比已勾选，定时刷新与两级自动切换处于关闭状态。](assets/guide/settings.png)

Windows 的定时刷新会在客户端运行且断开连接时，每 24 小时刷新当前 HTTPS 订阅。想立刻获取服务商的新节点，可点订阅卡片上的刷新按钮。

</details>

**软件更新与订阅刷新有什么区别？** 前者访问 GitHub 获取新版本，后者访问你的订阅服务商。自动检查更新默认开启，直连检查时 GitHub 能看到原网络公网 IP。Windows 启动时先直连检查，连接成功后通过本机代理再查一次。可在「设置 → 软件更新」关闭。

## 常见问题

### 一开住宅就断网，或者只有部分网站能打开

先固定一个具体节点和一个出问题的网址。每次只改一项，然后用同一浏览器重新访问。对照期间请关闭不能走普通线路的应用。

| 对照结果 | 接下来查什么 |
| --- | --- |
| 关闭住宅仍然打不开 | 先换一个订阅节点，再检查浏览器代理、订阅规则和目标网站。普通线路恢复后再开住宅。 |
| 普通线路正常，一开住宅就全部失败 | 检查住宅入口协议、端口和认证。保留相同的住宅配置，只换前置节点重试。 |
| 住宅规则下失败，住宅全局下成功 | 检查该域名及其登录、静态资源域名是否命中了不同的规则。也要核对应用的独立策略。 |
| 出口 IP 正常，YouTube 能开，其他网站仍然失败 | 订阅节点、住宅服务商或目标站都可能对特定连接有限制。对比不同前置和同一住宅的结果，记录失败阶段。仅凭出口地区或节点协议无法判定原因。 |

Windows 下保持住宅已加载，在「诊断」点 **六站排查**。如果能打开首页，但聊天或推送反复断开，可再用实际服务的 WebSocket 地址单独测试。

![诊断页。六站排查旁可以导出日志，下方可分别测试 HTTP 和 WebSocket。](assets/guide/diagnostics.png)

| 看到的结果 | 能说明什么 |
| --- | --- |
| 住宅 CONNECT 返回 `407` | 住宅入口要求代理认证。核对账号、密码和服务商要求的认证方式。 |
| CONNECT 成功，TLS 握手失败 | 代理已接受隧道请求。检查失败发生在住宅入口还是目标网站，再核对协议、系统时间和证书提示。 |
| 浏览器能打开，测试返回 `HEAD 403` | 网站拒绝了这次探测。浏览器的请求方式、Cookie 和登录状态可能不同。以实际使用结果为准。 |
| `HEAD 200` 或 `302` | 收到成功或跳转响应。登录、页面资源和长连接需要分别验证。 |

<details>
<summary><strong>显示已连接，但浏览器出口没变</strong></summary>

确认首页当前的接管方式。手动代理需要在浏览器或应用中填入地址。用系统代理时，检查扩展、应用自带代理和直连规则。若更换的只是前置节点，且仍使用同一个固定住宅出口，IP 保持不变是正常现象。

</details>

<details>
<summary><strong>Windows 上 Codex 远程控制只有打开 TUN 才能连接</strong></summary>

Codex 远控依赖 WebSocket 长连接。如果后台连接绕过 Windows 系统代理，TUN 可以接管这类流量。「住宅全局」只影响已经进入 RelayHarbor 的流量。

`respect_system_proxy` 是 Codex 的实验性选项，让 Codex 尝试遵循系统代理设置。它不会开启远控或授权新设备。如果系统代理下远控已正常，无需改动。

**重启 Codex 会中断远程会话，请在能操作本机时尝试。** 在 PowerShell 运行 `codex features list | Select-String respect_system_proxy`。若该项显示 `false`，可运行 `codex features enable respect_system_proxy`。连接 RelayHarbor 的「系统代理」后，完全退出并重开 Codex，再从已授权设备测试连接。

实际效果取决于 Codex 版本和网络环境。若仍失败，可继续使用 TUN。若要撤销本次启用，运行 `codex features disable respect_system_proxy` 并重启 Codex。详见 [Windows 远控排查步骤](windows/README.md#codex-远程控制只有在-tun-下才能连接)。

</details>

<details>
<summary><strong>住宅测速显示「未测速」，或地图缺少一段连线</strong></summary>

先确认客户端处于连接状态，住宅策略已加载，并且前置是可用的具体节点。点首页「线路延迟 → 测速」。切换前置后需要重新测量，旧线路的结果不能代表当前线路。

节点名称缺少可识别的地名时，地图可能无法定位它。点「刷新 IP」重试出口查询，并查看地图下方的线路文字。连线缺失时，用实际网站访问结果和诊断记录继续判断。

</details>

<details>
<summary><strong>TUN 无法开启，或异常退出后网络没有恢复</strong></summary>

先关闭不能直连的应用。检查是否已有 VPN、其他虚拟网卡或系统代理正在接管，是否启用了应用分流或 Firefox 绑定。提示离线分流库缺失时，记下具体文件名，核对订阅所需的 GeoIP 或 GeoSite 数据。

Windows 出现恢复提示时，点「恢复联网」。Mac 请切回原网络位置，按提示修复系统代理。无需重置整台电脑的网络，也不要批量删除路由。

</details>

如果仍然失败，请记录**平台和版本、接管方式、住宅开关、同一网站的对照结果、失败阶段及状态码**。Windows 可通过「诊断 → 导出日志 ZIP」保存现场。分享前先检查日志中的节点地址、响应头、订阅链接和账号信息。

## 升级与退出

- **Windows 1.2 候选版、1.2.1、1.2.2 和 1.2.3** 可以直接升级到 1.2.4。打开「设置 → 软件更新 → 检查更新」。发现新版后点「下载更新」，签名校验通过后点「重启更新」。更新会断开代理，新版启动后请手动连接。1.1.1 及更早版本需先手动下载安装一次。
- **Android 1.1.1 起** 在首页或「工具 → 版本更新」点「下载并安装」，校验后按系统提示确认。旧版用户请先手动覆盖安装 1.1.1，保留原应用和数据。
- **Mac 1.0.5** 在「设置 → 软件更新」检查。下载新版后，从菜单栏完全退出旧版，再替换应用，保留配置和钥匙串。

桌面版关闭窗口后仍可能保持连接。只想停止代理，关闭首页连接开关即可。要退出程序，Windows 选「设置 → 完全退出」，Mac 从菜单栏退出。

---

**各平台手册**　[Windows](windows/README.md) · [Android](android/README.md) · [macOS](macos/README.md)<br>
**构建与验证**　[Windows 构建](windows/RELEASE.md) · [TUN 验收](docs/tun-validation.md) · [Android 构建](android/BUILD.md) · [macOS 构建](macos/BUILD.md)<br>
**第三方组件**　[Windows](windows/THIRD-PARTY.md) · [Android](android/NOTICE.md) · [macOS](macos/NOTICE.md)

[回到顶部](#guide-top)
