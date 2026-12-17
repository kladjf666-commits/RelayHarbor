# RelayHarbor · Windows 端同步清单

请先检查本地更改，拉取 GitHub `main` 最新代码。工作区干净且可快进时使用 `git pull --ff-only origin main`。若本地另有工作，保留并协调合并。以已完成的 Windows 提交 `cba705f` 为基线，对齐 [Mac 构建 4](../Handoff.md) 的浏览器功能。请在 Windows 端实现、离线测试并更新 [Windows 说明](README.md)。

## 本次要同步的功能

### 列表与按浏览器保存

在 [MainForm.cs](MainForm.cs) 将固定启动按钮改为可刷新的浏览器列表，至少覆盖 Chrome、Edge、Firefox。复用 `FindBrowserExecutable`，按稳定的应用标识区分渠道和浏览器，去重。只给已适配浏览器提供操作。新增浏览器默认保留原设置，升级时保留旧版用户的接入意图。参考 [main.m](../main.m) 的 `installedBrowsers`、`browserMode`、`reloadBrowsers:` 和 `startBrowser:`。

每行有联网方式和启动按钮。按浏览器在用户运行目录原子保存，读取失败时提示并阻止误启动。写入失败回显上次选择。提示选择在下次通过助手启动时生效。浏览器已运行时先提示用户完全退出，不能静默结束进程。保留 Windows 自身的进程检查和命名管道。

| 每行选择 | Chromium 系 | Firefox 脚本动作 | 启动条件 |
| --- | --- | --- | --- |
| 独立代理 `gateway` | 保留现有 18758 代理及 DNS、QUIC、WebRTC 限制 | `on` | 策略有效且入口就绪。开启保护时检查已保存的住宅配置 |
| 本地直连 `direct` | 仅传 `--no-proxy-server`，去掉代理、强制解析失败等独立参数 | `direct` | 不依赖助手入口、住宅凭据或独立开关 |
| 原有设置 `original` | 不附加网络参数 | `off` | 按原设置启动，不依赖助手入口 |

修改 `CheckLaunch` 和 `StartBrowser`，让启动条件取决于行内选择。不要把无效或变更中的独立策略静默降级到直连。仅已接入的独立项随下方开关热切换，开时走住宅并逐连接核验，关时交回 Clash。直连不按国家过滤，不修改系统 DNS、系统代理或 TUN，实际流量仍可能被 VPN 或 TUN 接管。

### Firefox 配置目录与 DNS

1. 扩展 `FindFirefoxProfile`。单独保存选定目录，增加「换目录」。校验目录身份和 `prefs.js`，拒绝已被替换的目录。升级优先复用唯一有效的旧管理记录。多份记录或原目录无效时让用户选择，取消不覆盖上次选择。目录记忆要独立于恢复偏好时清空的 `firefox-managed.json`。
2. 让 `ConfigureFirefox` 显式接收行内动作。复用根目录 [firefox_prefs.py](../firefox_prefs.py)，用 Windows 的 Python 解释器执行 `-I -B "<脚本>" <动作> "<目录>"`，不要传 Mac 的 `--mac`。核对安装包带的是新脚本。调用失败就中止启动，不能静默使用别的配置。
3. 每次直连启动都应写入 `network.proxy.type=0` 和 `network.trr.mode=5`，让 Firefox 使用系统 DNS。保留独立模式原有限制。「原有设置」仅恢复所选目录里由助手管理的偏好。移除 `OnPolicyChanged` 关闭开关时对所有 Firefox 配置调用 `ConfigureFirefox(null)` 的逻辑，否则直连设置会被误撤销。
4. 保留 `cba705f` 的入口归属核验、端口冲突处理、连续切换队列、保存保护，以及旧策略兼容行为。无需改动 Mac、Android、Clash 分流、用户节点或订阅。

### 新增回归用例

- 临时运行目录下模拟多个浏览器，测试刷新、重启、逐项保存、损坏文件和写入失败。覆盖独立入口离线时仍可选择直连、原有设置。检查 Chromium 直连参数不残留 `--proxy-server` 或 `--host-resolver-rules`。
- Firefox 用含空格和中文的临时目录，覆盖首次选择、换目录、取消、目录被替换、旧记录迁移。按「直连 → 独立代理 → 直连 → 重复启动 → 原有设置」验收，逐步核对 DNS、偏好快照和管理标记。关闭独立开关不能修改直连目录。
- 参考 [共享测试](../tests/test_browser.py) 和 [Mac 离屏测试](../tests/macos_ui.m)，补充 [Windows 界面用例](../tests/windows_ui.cs) 和 [Windows 测试入口](../tests/test_windows.py)。用模拟启动器核对参数，无需访问真实网站。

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
