# RelayHarbor 架构索引

- Windows 0.3 独立版由 WPF、普通权限后台和自有 Mihomo 进程组成。参见 [当前版本](../windows/RELEASE.md) 和 [设计说明](windows-standalone-plan.md)。早期任务卡保留作为开发记录，功能状态以当前版本说明为准。
- [Android](../android/AGENTS.md) 使用 VpnService 和原生桥接，独立管理订阅。
- [macOS](../macos/AGENTS.md) 的开发目标是独立内核，旧版代码迁至 [legacy](../macos/legacy/)。

## Windows 外挂 Clash 版架构

Windows 客户端负责交互和状态展示。Python 后台负责持久化、路由编译和 Firefox 入口。Mihomo 负责实际转发。用户仍在 Clash Verge Rev 选择前置节点，助手不会接管系统代理或自动开启 TUN。

## 从点击到生效

```mermaid
flowchart TD
    UI["WPF · 应用目录与策略编辑"] -->|标准输入输出| Session["relay.py · 会话与入口"]
    Session --> Engine["engine.py · 状态与变更"]
    Engine -->|读取和原子写入| State["DPAPI · 当前用户"]
    Engine --> Router["routing.py · 策略编译"]
    Router --> Core["shared/control.py · 订阅改写与本机 IPC"]
    Engine -->|应用与回读| Core
    Core --> M["Mihomo"]
    Normal["已接入 Clash 的应用"] --> M
    FF["指定 Firefox 配置"] --> Gate["strict.py · 本机专用入口"]
    Gate -->|鉴权与链路核验| M
    M -->|住宅分支| Front["Clash 前置"] --> Exit["住宅出口"]
    M -->|原订阅分支| Original["直连、拒绝或原代理"]
```

1. [Harbor.cs](../windows/Harbor.cs) 负责窗口、托盘和私有子进程通信。[AppCatalog.cs](../windows/AppCatalog.cs) 合并本机注册、开始菜单、应用清单和可选的 WinGet 本地目录。名称只用于查找，策略依据核对过的完整 EXE 路径。
2. [engine.py](../windows/engine.py) 读取用户状态与内核现状，检查请求版本、未完成标记、Clash 模式和运行配置。修改 Firefox 偏好前确认所选配置可写且未在使用。
3. [routing.py](../windows/routing.py) 在原订阅基础上构建候选规则。[control.py](../shared/control.py) 保留原策略组，以 `dialer-proxy` 将住宅出站连接到前置节点。助手修改当前内核运行配置，不把住宅凭据写进订阅源文件。
4. 需要应用路由时，后台写入 `applying` 标记，加载候选配置，再核对模式、代理组、规则目标与订阅指纹。确认后提交本地状态。写入中断或回读失败时，内核可能已经发生变化。先刷新，再关闭住宅或重新应用，不能仅凭上次保存的开关判断现状。

## Windows 重载保护

[guard.py](../windows/guard.py) 从普通「仅住宅 IP」应用提取完整路径。保存策略时在 Verge 默认透传脚本和运行缓存中预置按路径匹配的 `RH_Only_Deny` 拒绝分支。正常经过脚本的重载与直接读取受保护缓存都会先拒绝这些应用，其他流量继续走原订阅。脚本和缓存只包含拒绝策略，不保存住宅凭据。写入前检查文件是否变化，提交失败时仅对内容仍匹配的文件回滚。

实时编译先剥离保留分支，按下表加载内存策略。[relay.py](../windows/relay.py) 用同一把锁串行执行用户操作和后台检查。存在受保护的普通 EXE 时，每轮间隔约一秒。核对源文件、脚本、运行模式、进程查找、规则签名与住宅出站的前置选择。如果检查失败，尝试重新加载「原订阅 + 指定路径拒绝」，恢复内核规则模式。按 `metadata.processPath` 精确匹配当前连接，逐条关闭，不调用全局清空接口。只有回读拒绝规则并完成已有连接处理后才显示已阻断。策略失效后由用户重新应用。

脚本被跳过、控制接口不可用、进程归属缺失或请求绕过内核时，无法保证持续阻断。系统代理和 TUN 均由用户管理。回环测试覆盖重载、节点不可达、切换直连、旧连接关闭和其他应用分流，不涉及真实 TUN 或真实出口探测。

## 路由优先级

| 顺序 | 条件 | 处理 |
| --- | --- | --- |
| 1 | 已绑定 Firefox 的「仅住宅 IP」 | 所选配置进入独立回环入口。同一 EXE 下的其他配置不套用这条进程限制 |
| 2 | 其他「仅住宅 IP」 | 命中进程路径时优先使用住宅出站，后接相同路径的拒绝规则。住宅关闭时仍保留拒绝 |
| 3 | 「原 Clash 规则」 | 住宅开启时跳转到原订阅规则副本，并保留嵌套子规则。关闭时使用原订阅 |
| 4 | 未单独设置 | 按[默认模式表](../README.md#怎么选模式)分流。全局模式的局域网例外排在进程策略之后 |

[relay.py](../windows/relay.py) 管理入口生命周期。[strict.py](../windows/strict.py) 接收 Firefox 的 HTTP 与 CONNECT 请求，[browser_proxy.py](../shared/browser_proxy.py) 配合本机控制接口核验出站。切换时撤销旧入口授权，关闭旧会话。核验失败不回退到混合端口。完整的公网 IP 检测和系统级断网保护尚未实现。

## 兼容性与验证

- 保留 WPF 预览版使用的 `v2` 用户数据目录、单实例互斥量和 Firefox 偏好标记。源码只有一个 Windows 构建入口。应用目录更新导致路径改变时需重新选择。
- [macos/](../macos/) 暂时保留旧版原生实现，安装时使用共享模块的副本。后续开发按 [macOS 交接](../macos/AGENTS.md) 验收。
- [Windows 测试说明](../windows/README.md#离线验证) 分为策略单测、WPF 与后台通信、独立内核回环和临时 Firefox 配置。测试结果只覆盖对应入口，无法证明所有网络连接均被接管。
