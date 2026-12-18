# RelayHarbor · 住宅 IP 助手

RelayHarbor 让指定应用通过前置节点和住宅代理联网。你可以让浏览器只用住宅出口，同时让下载器继续按原订阅分流。应用保存策略后，照常打开即可。

## 下载

| 平台 | 当前版本 | 安装与说明 |
| --- | --- | --- |
| Windows x64 | [2026.12.18 定版 · ZIP](https://github.com/kladjf666-commits/RelayHarbor/releases/download/windows-2026.12.18/RelayHarbor-Windows-2026.12.18-x64.zip) | 依赖本机 Clash Verge Rev 和 Python。完整解压后先运行 `Setup.cmd`，再打开 `RelayHarbor.exe`。[使用指南](windows/README.md) |
| Android 10+ | [0.2.0 · ARM64 手机 APK](https://github.com/kladjf666-commits/RelayHarbor/releases/download/android-0.2.0/RelayHarbor-0.2.0-arm64-v8a.apk) · [x86_64 模拟器 APK](https://github.com/kladjf666-commits/RelayHarbor/releases/download/android-0.2.0/RelayHarbor-0.2.0-x86_64.apk) | 独立 VPN 测试版，支持保存多份 Clash Meta 订阅并在首页切换。[安装与使用](android/README.md) |
| macOS | 尚未对齐 | 现有客户端保留供迁移，详见 [Mac 开发交接](macos/AGENTS.md) |

在 [Windows 发布页](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/windows-2026.12.18) 和 [Android 发布页](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/android-0.2.0) 可查看对应源码和 SHA-256 校验值。Windows 是桌面端的功能基准。

![Windows 规则模式下为 Firefox 单独设置仅住宅 IP，使用虚构的示例配置](assets/windows-home.png)

## Windows 快速开始

准备好 Windows x64、.NET Framework 4.8、Python 3.9 或更高版本，以及已加载订阅的 Clash Verge Rev。使用真实的本机 Python 安装，构建脚本会跳过 Microsoft Store 执行别名。WinGet 可选。

1. 在 Clash 中选择可用的前置节点，开启选择记忆，**让 Clash 始终保持规则模式**。助手里的「全局模式」只改变住宅分流。
2. 将 ZIP 完整解压到可写目录，双击 `Setup.cmd`。它会定位 PATH 中的 Python 并配置可选的 WinGet 应用搜索。之后双击 `RelayHarbor.exe` 即可。设置脚本不会下载安装依赖。
3. 点击「配置代理」，填写 HTTP、HTTPS 或 SOCKS5 住宅代理，保存后选择模式并开启住宅 IP。
4. 需要单独设置时，点击「添加应用」→「读取应用」，搜索名称、EXE 或路径。核对结果，选定策略并确认添加。移除后自动恢复顶部设置。

**升级已有的「仅住宅 IP」规则**时先退出受保护的应用和旧版托盘程序。打开新版，在「运行详情」点「重新应用」，住宅关闭时点「应用保护」。确认重载保护和应用状态后再启动应用。助手会为普通 EXE 更新 Verge 默认全局脚本和运行缓存中的拒绝规则，遇到自定义脚本会停止写入。详见[重载保护](windows/README.md#前置节点变化与断网保护)。

从源码构建时，在仓库根目录用 PowerShell 运行以下命令。

```powershell
.\windows\build.ps1
.\build\RelayHarbor\RelayHarbor.exe
```

请保留整个构建目录，其中包含后台脚本和本机的 `python.path`。用过双开关旧版时，先在旧版关闭两个开关并退出。使用过 WPF 预览版时，从托盘退出预览版后再启动，原有设置会保留。

## Android 快速开始

1. 手机通常选 ARM64 安装包。从 0.1.2 升级可直接覆盖安装，原订阅会保留为当前订阅。**不要先卸载**，否则会清除本机设置。
2. 首次使用时，先停止其他 VPN 的自动连接。在「订阅」导入 HTTPS 链接或本地 YAML，到首页选择节点、连接 VPN 并测速。
3. 在「订阅」点「＋ 添加」保存更多订阅。**每次启用一份**，在首页点当前订阅即可切换。各份订阅独立保存节点选择、住宅前置和服务商返回的用量。添加或刷新备用订阅不影响当前连接。[查看操作截图](android/README.md#020-多订阅)
4. 配置住宅代理，在「应用」设置独立策略。这些设置由所有订阅共用。**VPN 和住宅 IP 是两个独立开关**，断开 VPN 会解除应用保护。

## 怎么选模式

下表适用于 Windows 已进入 Clash 的请求，或 Android VPN 连接期间接管的请求。Windows 助手不会自动修改系统代理或开关 TUN。

| 应用设置 | 住宅关闭 | 规则模式 | 全局模式 |
| --- | --- | --- | --- |
| 未单独设置 | 原订阅 | 保留直连和拦截，代理请求增加住宅出口 | 保留回环和识别到的本地子网，公网 TCP 经住宅，其余未支持流量拒绝 |
| 仅住宅 IP | 阻断受管请求 | 经前置节点和住宅出口 | 经前置节点和住宅出口 |
| 原 Clash 规则 | 原订阅 | 原订阅 | 原订阅 |

例如，希望 Firefox 始终使用住宅出口，下载器保留订阅原有的直连与拦截，就分别选择「仅住宅 IP」和「原 Clash 规则」。其他软件无需添加。

**目前没有系统级断网保护。** 普通应用依赖 Mihomo 识别完整进程路径。绕过 Clash、共享宿主、子进程或已有连接可能不受约束。Firefox 的「仅住宅 IP」通过所选个人配置的专用入口处理网页请求，绑定或解除前需退出该配置。住宅链路失败时，受管请求不会主动回退直连。界面显示的是本机路由状态，公网出口需要单独验证。

## 前置节点故障与恢复

| 情况 | Windows 2026.12.18 | Android 0.2.0 |
| --- | --- | --- |
| 前置暂时不可达 | 住宅请求失败，链路恢复后可重试 | 同左，VPN 已连接不等于住宅可达 |
| 前置切到直连、配置失效 | 尝试拒绝仅住宅应用并逐条关闭可识别的旧连接，其他应用按原订阅处理 | 切换时保留 VPN 接管。前置不安全时仅住宅应用被拒绝，其他应用按原订阅处理 |
| 更新失败 | 在「运行详情」核对前置和重载保护，确认后重新应用 | 尝试回滚。若回滚也失败，尝试仅接管并阻断受保护应用，其他应用临时使用系统网络 |

**出现「待确认」或「无法确认阻断」时，先暂停敏感应用。** 两端都依赖流量归属识别，自动检测有间隔。Android 的共享 UID、系统代发和 VPN 授权撤销也会影响保护范围。详见[实现与边界](docs/architecture.md)。

### Windows 状态与恢复

- 按 F5 刷新。切换订阅或重载 Clash 后，进入「运行详情」检查并按需重新应用。
- 关闭住宅仍会保留「仅住宅 IP」的阻断。要恢复原订阅，先移除独立策略，再关闭住宅并核对状态。直接退出助手不会自动撤销内核中已加载的规则。
- Windows 使用当前账户的 DPAPI 加密保存 `%LOCALAPPDATA%\RelayHarbor\v2\state.bin`。请勿提交代理凭据、订阅、个人配置或运行状态。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| [windows/](windows/) | WPF 桌面程序、应用发现、路由编译、状态管理和 Firefox 入口 |
| [android/](android/) | 独立 VPN、多订阅管理、策略组选择和按包名分流 |
| [shared/](shared/) | Windows 和 macOS 复用的 Mihomo 控制接口、订阅改写和代理链路核验 |
| [macos/](macos/) | 保留的 macOS 原生客户端与迁移说明，功能尚未对齐 Windows |
| [tests/](tests/) | 单元测试、离屏界面测试、独立 Mihomo 和 Firefox 回环测试 |

## 离线验证

```powershell
.\windows\build.ps1 -Test
python -B -S -X utf8 -m unittest discover -s tests
```

第一条命令构建应用，使用临时配置验证 WPF 交互和后台通信，并生成界面预览图。第二条运行跨平台单元测试，自动跳过当前平台不适用的用例。更多验证步骤见 [Windows 离线验证](windows/README.md#离线验证) 和 [macOS 验收要求](macos/AGENTS.md)。
