# RelayHarbor · 住宅 IP 助手

RelayHarbor 在 Clash Verge Rev 的前置节点后增加一跳住宅代理。你在 Clash 里选节点，在助手里决定哪些请求使用住宅出口。可以给单个应用设置例外，之后照常从桌面、开始菜单或外部链接打开它。

**Windows 是当前功能基准。** [Windows 使用指南](windows/README.md) · [Android 独立 VPN](android/README.md) · [实现与边界](docs/architecture.md) · [macOS 开发交接](macos/AGENTS.md)

**Android 测试版**可直接导入 Clash Meta YAML 或 HTTPS 订阅，在应用内运行 Mihomo。手机无需同时运行 Clash。VPN 与住宅开关相互独立，断开 VPN 会停止所有独立应用策略。安装、构建和限制见 [Android 指南](android/README.md)。

![Windows 规则模式下为 Firefox 单独设置仅住宅 IP，使用虚构的示例配置](assets/windows-home.png)

## 在 Windows 上运行

准备好 Windows x64、.NET Framework 4.8、Python 3.9 或更高版本，以及已加载订阅的 Clash Verge Rev。使用真实的本机 Python 安装，构建脚本会跳过 Microsoft Store 执行别名。WinGet 可选。

1. 在 Clash 中选择可用的前置节点，开启选择记忆，**让 Clash 始终保持规则模式**。助手里的「全局模式」只改变住宅分流。
2. 在仓库根目录打开 PowerShell，运行下方两条命令。脚本只使用本机已有的编译器和依赖。
3. 点击「配置代理」，填写 HTTP、HTTPS 或 SOCKS5 住宅代理，保存后选择模式并开启住宅 IP。
4. 需要单独设置时，点击「添加应用」→「读取应用」，搜索名称、EXE 或路径。核对结果，选定策略并确认添加。移除后自动恢复顶部设置。

```powershell
.\windows\build.ps1
.\build\RelayHarbor\RelayHarbor.exe
```

请保留整个构建目录，其中包含后台脚本和本机的 `python.path`。用过双开关旧版时，先在旧版关闭两个开关并退出。使用过 WPF 预览版时，从托盘退出预览版后再启动，原有设置会保留。

## 怎么选模式

顶部设置只作用于**已进入 Clash 的流量**。助手不自动修改系统代理或开关 TUN。

| 应用设置 | 住宅关闭 | 规则模式 | 全局模式 |
| --- | --- | --- | --- |
| 未单独设置 | 原订阅 | 保留直连和拦截，代理请求增加住宅出口 | 保留回环和识别到的本地子网，公网 TCP 经住宅，其余未支持流量拒绝 |
| 仅住宅 IP | 阻断受管请求 | 经前置节点和住宅出口 | 经前置节点和住宅出口 |
| 原 Clash 规则 | 原订阅 | 原订阅 | 原订阅 |

例如，希望 Firefox 始终使用住宅出口，下载器保留订阅原有的直连与拦截，就分别选择「仅住宅 IP」和「原 Clash 规则」。其他软件无需添加。

**目前没有系统级断网保护。** 普通应用依赖 Mihomo 识别完整进程路径。绕过 Clash、共享宿主、子进程或已有连接可能不受约束。Firefox 的「仅住宅 IP」通过所选个人配置的专用入口处理网页请求，绑定或解除前需退出该配置。住宅链路失败时，受管请求不会主动回退直连。界面显示的是本机路由状态，公网出口需要单独验证。

## 状态与恢复

- 按 F5 刷新。切换订阅或重载 Clash 后，进入「运行详情」检查并按需重新应用。
- 关闭住宅仍会保留「仅住宅 IP」的阻断。要恢复原订阅，先移除独立策略，再关闭住宅并核对状态。直接退出助手不会自动撤销内核中已加载的规则。
- Windows 使用当前账户的 DPAPI 加密保存 `%LOCALAPPDATA%\RelayHarbor\v2\state.bin`。请勿提交代理凭据、订阅、个人配置或运行状态。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| [windows/](windows/) | WPF 桌面程序、应用发现、路由编译、状态管理和 Firefox 入口 |
| [android/](android/) | 独立 VPN、订阅导入、策略组选择和按包名分流 |
| [shared/](shared/) | 两个平台复用的 Mihomo 控制接口、订阅改写和代理链路核验 |
| [macos/](macos/) | 保留的 macOS 原生客户端与迁移说明，功能尚未对齐 Windows |
| [tests/](tests/) | 单元测试、离屏界面测试、独立 Mihomo 和 Firefox 回环测试 |

## 离线验证

```powershell
.\windows\build.ps1 -Test
python -B -S -X utf8 -m unittest discover -s tests
```

第一条命令构建应用，使用临时配置验证 WPF 交互和后台通信，并生成界面预览图。第二条运行跨平台单元测试，自动跳过当前平台不适用的用例。更多验证步骤见 [Windows 离线验证](windows/README.md#离线验证) 和 [macOS 验收要求](macos/AGENTS.md)。
