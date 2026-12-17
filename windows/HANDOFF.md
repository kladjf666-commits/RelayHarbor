# RelayHarbor · Windows 端同步清单

以 `d042f86` 为对照基线。先核对 Windows 工作区的提交和未提交改动，保留已有工作。下文描述的是仓库源码差异，实际安装目录可能仍是旧版。可以对照 [安装脚本](install.ps1) 逐个比较脚本哈希。仓库里的 `gateway.py` 在安装后名为 `switch.py`。

## 保留现有转发逻辑

Clash 保持规则模式，前置节点由用户选择。助手顶部的全局代理是助手自己的分流选项。请保留 Windows 的 Edge 支持、命名管道和现有启动方式。macOS 专用的 Unix 套接字、LaunchAgent 和旧版进程交接逻辑无需移植。

两端安装时都使用仓库根目录的 `control.py`、`gateway.py`、`browser_proxy.py` 和 `firefox_prefs.py`。入口轮换、快速切换时清理旧连接，以及旧核验失败时保留新连接，已经在共享代码实现。不要在 C# 中再实现一套路由。独立代理的预期行为见[开关组合](../README.md#开关组合)。

## 优先处理 Windows 的入口状态和启动条件

1. 在 [gateway.py](../gateway.py) 的 `listener_state` 和 `browser_listener` 增加 Windows 分支。现版仅 macOS 发布监听状态，Windows 绑定失败会直接返回。Windows 需要区分本助手成功监听、端口被占用、后台离线。可用当前用户范围的进程间锁与状态记录。只在绑定成功后发布就绪，退出或崩溃后旧记录必须失效。启动失败的第二个实例不能覆盖第一个实例的状态。保留订阅观察任务。不要仅凭端口可连接、文件存在或旧 PID 判定入口归属，不向未知监听者发送请求。
2. 在 [MainForm.cs](MainForm.cs) 的 `ShowPolicy`、`UpdateBrowserStatus`、`OnPolicyChanged`、`StartBrowser` 中分别显示策略、入口状态和住宅路由状态。与 [main.m](../main.m) 对齐。后台未就绪、端口冲突或策略无效时，在关闭任何进程、写 Firefox 偏好或启动前拦截依赖入口的操作。Chrome、Edge 接入始终需要入口，Firefox 独立启动才需要入口。策略有效且独立关闭时允许正常启动 Firefox。无效策略应清楚提示阻断。旧值 `auto`、`strict` 按共享后台兼容逻辑处理。
3. 写入策略只表示已申请，启动进程只表示已请求启动。界面不要断言当前窗口已受保护。区分入口监听成功、单条连接核验成功和真实公网出口。不要为了显示状态发起公网探测。

## 同步切换与保存

- `SyncState` 忙时合并为一个待处理操作，保留用户最后一次明确选择。移除每次点击新建的 200 ms 重试定时器。后台读取不得覆盖用户切换，完成后重新读策略并刷新界面。顶部关闭返回 `browser_only` 属于成功，`mode` 应提示切回 Clash 规则模式。长组名截断时保留完整提示。
- `SaveConfig` 在写文件前再次检查。切换中、独立开关开启或状态为 `on`、`global_on`、`pending`、`bypass`、`browser_only`、`legacy` 时阻止覆盖。保留原子保存和用户权限限制，写失败时保留旧配置。处理切换超时后重新读取实际状态，避免误报成功。

## 离线验收

使用临时运行目录、模拟控制器和固定回环节点。不要操作正在使用的 Clash、切换真实或模拟节点、改订阅、安装后台、结束真实浏览器、访问公网或上传凭据。使用本机已有工具，缺少依赖时列出未跑的项目。

| 助手顶部 | 已接入浏览器独立关 | 已接入浏览器独立开 |
| --- | --- | --- |
| 关闭 | 原规则 | 住宅专用入口 |
| 遵循 Clash 规则 | 保留 DIRECT 和 REJECT | 两类目标均经住宅专用入口 |
| 助手全局代理 | 接管的 TCP 经住宅 | 住宅专用入口，逐连接核验 |

在同一后台跑开、关、开。增加端口冲突、崩溃后残留状态、策略损坏、连续操作、保存失败和未接入的普通窗口用例。认证失败、控制超时或连接元数据错配时，断言本机接收端没有收到浏览器请求内容。规则模式偶发直连目前未能稳定复现，不能仅凭全局模式下出口一致认定独立保护有效。

从仓库根目录执行以下检查。最后一项仅在已有可离线运行的本地内核时执行。

```powershell
python -B -m unittest discover -s tests
node tests/rules.js
powershell -NoProfile -File .\windows\build.ps1
if ($env:MIHOMO_BIN -and (Test-Path -LiteralPath $env:MIHOMO_BIN -PathType Leaf)) {
    python -B tests/loopback.py "$env:MIHOMO_BIN"
}
```

报告实际提交、Windows 构建结果、测试通过和跳过数量、尚未验证项。同步 [Windows 使用说明](README.md)。不要把 Mac 隔离测试当成 Windows 实机结果。
