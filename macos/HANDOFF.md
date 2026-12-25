# Mac1.0.5 正式版 · 构建 23

发布标签 `mac-1.0.5`。参见[构建说明](BUILD.md)和[验收记录](docs/validation-1.0.5.md)。本次正式发布包含下方 1.0.2 至 1.0.4 的本地改动。

- [系统代理助手](standalone/system_proxy.swift)曾在加锁成功后才刷新配置。长驻的 SCPreferences 会话在系统网络配置更新后可能被拒绝加锁，详见[苹果的签名比较](https://github.com/apple-oss-distributions/configd/blob/585b7f2fca293f4642d21d15c5daf187f63c4796/SystemConfiguration.fproj/SCPLock.c#L593-L645)。同一助手可跨应用重启短暂复用。旧版未记录 SCError，无法追溯当次确切错误码。
- 接管、还原和恢复遗留记录时先清空旧快照再加锁。仅配置过期（3005）与忙（3002）在写入前最多重试四次，合计等待 375 毫秒。拒绝授权不重试。[客户端](standalone/network.py)区分接管前的锁错误及助手断连，诊断记录 `proxy.lock.<状态码>` 或 `proxy.closed`。
- [网络回归](standalone/test_network.py)使用临时 plist、真实 SCPreferences 缓存、模拟加锁与写入。覆盖连续开关、配置变更、短暂和持续锁冲突、拒绝访问、恢复及保留第三方修改。未在真实系统网络设置上做写入验收。
- macOS 27 arm64 上 33 项客户端、56 项网络、19 项自动化、5 项更新及 4 项后台服务复测通过。首轮模拟 TUN 重连出现一次 BrokenPipeError，网络整套复跑及单独 15 次重连没有复现，原因未定。已核对签名和 ZIP，原位替换并打开 `~/Applications/RelayHarbor.app`，替换前后系统代理一致。首次接管仍需用户授权更新系统助手。

# Mac1.0.4 本地测试版 · 构建 22

当时的正式版为 Mac1.0.1。在此工作区使用[构建说明](BUILD.md)的完整构建命令时，将验收路径和 ZIP 目录中的版本号改为 `1.0.4`。

- [首页](standalone/RelayHarbor.swift)每次启动默认选中系统代理，点击开关才接管。手动代理与 TUN 仍可切换，同一次运行内断开后保留所选方式。首页、设置和连接请求共用同一选项。未连接时后台仍为空闲状态，隔离会话禁用系统接管。
- [网络通知处理](standalone/ClientModel.swift)按接口、网关和 IP 协议可用性合并事件，等待路径稳定 1 秒再由常规轮询消费。接管成功已触发新出口查询，清除这次接管期间积累的通知。保留实际换网、断网重连和唤醒复查，唤醒回调不直接发送命令。
- [出口检测](standalone/automation.py)在固定住宅前置、普通全局及直连下忽略订阅策略组的自动排序。规则依赖策略组时仍保留变化检测。首次连接前的原 IP 和接管后的出口各测一次，正常成功后约 60 秒复测，失败仍按 5、15、60 秒退避。已有结果时后台复查不再把地图和标题切回检测状态。
- [回归](standalone/test_automation.py)模拟固定住宅前置下无关策略组变动，覆盖请求进行中、请求完成后、切前置及切网。[原生界面测试](standalone/test_atlas.swift)覆盖首次接管、重复通知、短暂抖动、唤醒与手动切网。
- macOS 27 arm64 上通过客户端 33 项、网络 54 项、自动化 19 项、更新 5 项、后台服务 4 项，共 115 项。已验证签名和 ZIP 解包一致性，原位替换 `~/Applications/RelayHarbor.app` 后确认新版已启动，系统代理处于断开状态。真实订阅的首次接管和公网出口由用户手动测试。本版未发布。

# Mac1.0.3 本地测试版 · 构建 21

- [进程监督](standalone/lease.py)直接启动应用包内经校验的 Mihomo 和 Xray。工作目录、配置、凭据、端口和进程租约仍按实例隔离。自定义内核输入先复制到私有目录。复用原有 libproc [端口归属检查](standalone/socket_owner.h)，在每次控制连接发送前进行核验，动态库不可用时调用原命令行工具。
- 诊断页计时从点击到应用收到操作结果，包括排队和授权。后台另记 `route.timing`，分阶段耗时不包含公网网页加载。住宅出口尚未核实时显示「代理已开」。
- 已通过 114 项测试并安装。相同的 105 节点、两份地理库、模拟系统代理和 Xray 住宅回环对照中，三轮从开启到取得测试 HTTPS 页面中位数从 2.47 秒降至 0.84 秒，切前置从 1.23 秒降至 0.40 秒。复测命令为 `RELAY_TEST_TIMING=1 /usr/bin/python3 -B -S macos/standalone/test_network.py "$app" -v Sessions.test_system_xray_time_to_first_page`。未测个人订阅或公网延迟。

# Mac1.0.2 本地候选版 · 构建 20

当时的正式版为 Mac1.0.1。使用[构建说明](BUILD.md)的完整构建命令，当前工作区将验收路径和 ZIP 目录中的版本号改为 `1.0.2`。只在临时目录使用虚构订阅验收。该版本曾安装测试，未发布。

- [连接与测速](standalone/automation.py)参考 Windows [network_watch.py](../windows/network_watch.py)。连接时并行获取原 IP，系统代理或 TUN 开始接管前禁止直连探测再发送新请求。切换时复用上次已确认的出口，切换后异步复测，避免为旧线路等待。Mihomo 在私有控制器批量关闭连接后仍核验旧 ID 已消失。
- [首页](standalone/RelayHarbor.swift)按策略组测速，全局和住宅按全部节点测速。结果逐个返回。跨订阅、刷新模型、切换接管或切网时清缓存。自动优选使用已有成功结果，无可用缓存时每批并发测试 6 个，选择首个有成功结果的批次中延迟最低的节点。开启住宅前若未指定前置，在同一检测内核中优选并验证完整链路，成功后才保存。
- 自动选择按订阅记忆。手选具体节点退出自动选择。每 30 秒检查一次前置，失败约 15 秒后再测。连续失败才尝试替换，切换后冷却 120 秒。沿用 Windows 的双目标检测与备用订阅开关。住宅出口自身故障不会使应用绕过住宅。
- macOS 27 arm64 完整包已通过严格签名、ZIP 解压校验及 111 项本机测试（网络 51、服务 4、自动化 18、更新 5、客户端 33）。模拟 IP 服务延迟 4 秒。普通开启从 4.92 秒降至 1.42 秒，手动组换节点从 3.72 秒降至 0.17 秒。40 条活动连接切换后旧连接归零。测试不含公网、真实住宅账号或管理员授权，未修改本机系统网络。

# Mac1.0.1 正式版 · 构建 19

发布标签 `mac-1.0.1`。[构建与测试](BUILD.md)使用本机临时签名和加固运行时，详见[验收记录](docs/validation-1.0.1.md)。

- 带 TUN 的完整构建在首次接管时安装 [网络助手](standalone/system_proxy.swift)，通过 launchd 按需运行。管理员脚本只负责安装。主程序通过 [本机套接字](standalone/HelperChannel.swift) 发送自身后台 PID 与临时通道标识。助手检查对端用户、内核审计令牌、应用标识和安装时固定的 CDHash，然后回连同用户、同 PID 的后台。助手仅操作回环代理和原有 TUN 租约，不持有订阅、口令或用户提供的执行路径。切换用户、升级或重签后首次接管可能再次请求授权。手动代理不安装助手。
- 保留单 Mihomo TUN 和原有睡眠前释放策略。唤醒回调只标记网络变化，交由正常轮询处理。旧版开盖延迟期间可见登录窗口显示重配置超时，授权脚本在整个连接期间参与窗口服务事件处理，无法仅凭日志判定单一原因。
- [测试](standalone/test_service.py) 覆盖拒绝授权、签名不匹配、客户端重开、断开与异常退出、用户级 launchd 按需再启动。macOS 27 arm64 上共 102 项通过（网络 50、服务 4、自动化 10、更新 5、客户端 33）。已在实机安装系统级助手，核验系统代理和内核监听。用户确认重复授权与开盖延迟均已解决。尚未独立验证整机重启及其他 macOS 版本。

## 移除网络助手

故障恢复时先在原网络位置用应用恢复代理，保留恢复记录。要移除已安装的助手，先断开并完全退出应用，确认没有未恢复的代理。执行下方命令，若仍有租约则停止，不要删除记录。移除后再次接管会请求安装。

```sh
sudo /bin/sh -eu <<'REMOVE'
name=io.relayharbor.standalone.network
dir=/Library/PrivilegedHelperTools/$name
test ! -e "$dir/lease.plist"
if /bin/launchctl print "system/$name" >/dev/null 2>&1; then
    /bin/launchctl bootout "system/$name"
fi
/bin/rm -f "/Library/LaunchDaemons/$name.plist" "$dir/system-proxy" "$dir/tun-lease"
/bin/rmdir "$dir"
REMOVE
```

# RelayHarbor Mac1.0 交接（历史）

正式版标签 `mac-1.0`，构建号 18。保留已验证的单 Mihomo TUN。参见[发布构建](BUILD.md)、[使用说明](README.md)、[验收记录](docs/validation-1.0.md)和[更新模块](standalone/app_updates.py)。下方为历史开发记录。

[更新测试](standalone/test_updates.py)覆盖每次连接前后分别检查、24 小时复查、失败后 1 小时重试、关闭与手动检查。测试密钥会话默认禁用公开联网。更新页仅允许同一仓库的数字版本正式标签。程序不自动安装新版。

## 0.3.11 单内核 TUN（未发布）

Apple Silicon 本地包为 `build/mac0311/RelayHarbor.app`，构建号 17。旧版和在用进程保留原样。按用户最新要求，TUN 跟随 Clash Verge 的单内核设计。下方历史双内核记录不适用于当前版本。

- [Mihomo](standalone/core.py) 直接接收 utun 描述符并自动探测物理出口，保留相同的网卡参数用于启动、预检、提交和回滚。[权限助手](standalone/tunadapter/main.go) 直接使用 sing-tun，不接收订阅或住宅凭据。TUN 不启动 Xray，切回其他模式时恢复已保存的 HTTP 住宅偏好。
- 首页连接中切换手动、系统代理与 TUN。进出 TUN 自动重启 Mihomo，保留端口和节点。原连接可能中断，切换间隙可能直连。应用分流与 Firefox 绑定仍与 TUN 互斥。仅在用户开启跨订阅切换、主订阅全部节点连续失败时，在主内核中临时执行全拒绝预检，每轮最多测 4 个备用节点。
- 严格签名、网络 50 项、自动化 10 项和客户端 33 项通过。[专项与构建记录](standalone/README.md) 说明了验证边界。真实临时 utun 使用专用测试网段、虚构节点、回环 DNS 和本地 TLS。后续增加的单内核住宅检测、备用订阅和崩溃回收使用模拟路由与真实内核回归。未在日常网络接管全局流量，仍需独立 Mac 验证全局路由、DNS 注册、公网节点、切网和睡眠恢复。

## 0.3.10 TUN 节点测速与接管切换（未发布）

本地包为 `build/mac0310/RelayHarbor.app`，构建号 16。未覆盖旧包。0.3.9 上用已停用且留有拒绝解析上游的虚构订阅配置复现节点测速返回 503。0.3.10 的同一用例通过。未读取个人订阅，无法确认用户现场原因完全相同。

- 主页已连接时可切换手动、系统代理和 TUN。使用同一个主进程、端口及可复用的授权会话。切换涉及 TUN 时重载策略，已有连接可能中断，旧接管释放到新接管就绪之间可能直连。新方式失败时尝试恢复原模式，无法核验则断开。应用分流和 Firefox 绑定仍与 TUN 互斥。
- 签名校验通过。网络 46 项整组加 1 项住宅 HTTPS 切换专项、自动化 10 项、客户端 33 项通过。模拟设置下连续切换 6 次复用同一助手，另测失败恢复、节点与住宅全程测速以及本地 HTTPS 目标收到请求。
- 重新授权后，三种协议栈都在真实 utun4 存在时通过两个本机域名节点的延迟测试。测试网段 192.0.2.0/28 的 UDP DNS 与 TCP 双向转发均通过。断开后网络状态恢复，见 `build/mac0310/utun-live.log`。系统 DNS 注册、全局路由和实际系统代理写入未测试，未验证公网出口。

## 0.3.9 与 Windows 独立版统一图标（未发布）

本地包为 `build/mac039/RelayHarbor.app`，构建号 15。独立版构建时直接使用 Windows 独立版的 `assets/RelayHarbor-Beacon.ico`，保留 PNG 原始数据并封装为 macOS 图标。Dock、Finder、菜单栏和窗口共用该资源。网络功能沿用 0.3.8，真实网卡测试记录见下节。旧版兼容工具及 Windows 文件保持原样。

## 0.3.8 TUN 配置修复与真实网卡验证（未发布）

本地包为 `build/mac038/RelayHarbor.app`，构建号 14。保留旧包，暂停 GitHub 发布。首页保留 TUN 开关，协议栈等参数仍在「设置 → TUN 高级设置」。

- 0.3.7 助手生成的 JSON 将斜杠写成了 `\/`。随包 Mihomo v1.19.35 的 YAML 解析器报告 `yaml: found unknown escape character`。之前的 Python 测试重写了 JSON，绕过了问题。修复后用助手原始输出在三种协议栈与 DNS 开关的六种组合下复测，旧版均失败，新版均通过。已在 TUN 构建流程加入相同检查。
- macOS 27.0 arm64 上严格签名校验、42 项网络、10 项自动化及 33 项客户端测试均通过。用户授权的[专用网段实测](standalone/probe_utun.py)使用独立测试助手、包内监督程序及两份真实 Mihomo。三种协议栈依次创建 utun4，经网卡完成 UDP DNS 和 TCP 双向收发。每轮结束后网卡和测试路由消失，默认路由、系统 DNS 和代理保持原值。记录在 `build/mac038/plan-check.log` 与 `build/mac038/utun-live.log`。
- 本轮仅路由 192.0.2.0/28，测试助手禁用系统 DNS 注册与系统代理写入。仍需在隔离 Mac 核验完整应用接管、双栈路由、系统 DNS 优先级和恢复、公网出口、睡眠与切网。不要用日常网络做全局测试。

## 0.3.7 TUN 启动与诊断（未发布）

本地包为 `build/mac037/RelayHarbor.app`，构建号 13。用户在 0.3.6 看到「TUN 内核启动失败」，系统日志确认助手、监督程序和 Mihomo 均获准执行。旧版丢弃子进程输出及退出状态，无法反推当次失败根因。模拟网卡不支持批量收包所用的套接字选项，此结果仅适用于模拟环境。

- 改用普通收包，macOS 助手在内核报告网卡后用 SCDynamicStore 临时注册 DNS，后台比对实际路由与该网卡。保留首页入口和设置页的高级选项。
- 通过 42 项网络专项（41 项整组和新增的 DNS 帧单测）、10 项自动化和 3 项客户端专项，严格签名验证通过。临时测试目录中用真实内核接入本地域套接字模拟 utun，验证启动及 DNS 请求返回 Fake-IP。真实提权、utun 路由、动态 DNS 的生效和恢复未实测。保留旧包，不发布。

## 0.3.6 TUN 高级设置（未发布）

本地包为 `build/mac036/RelayHarbor.app`，构建号 12。首页选择 TUN 即可连接，原顶部参数卡片已移除。协议栈、DNS、MTU 和核验详情移至「设置 → TUN 高级设置」，沿用原有偏好键和连接参数。断开后可以编辑。网络后端及授权逻辑沿用 0.3.5，仍未实测真实接管。

## 0.3.5 本地集成包（未发布）

0.3.5 包为 `build/tun-full/RelayHarbor.app`，构建号 11。暂停 GitHub 发布、正式版改名和旧版清理。普通包仍为 0.3.3。详见 [TUN 操作说明](README.md#手动测试-tun) 和 [构建说明](standalone/README.md#035-本地集成包)。

- 本地集成包以同一条经过身份核验的 Unix 套接字复用系统代理和 TUN 授权。助手仅随应用存活。切换接管方式前必须断开原模式。不要将用户的订阅、口令、任意路径或控制器配置传给提权内核。
- TUN 支持 gVisor、Mixed 和 System，MTU 1280–1500，默认开启临时 DNS。模拟系统代理已关闭，使用实机 en0、无 IPv6 路由、原 DNS、临时存档和本地内核验证了授权前准备。未进行真实提权、系统路由及 DNS 写入、公网验收或动态切网。
- 本地临时签名严格验证通过。0.3.5 在 macOS 27 arm64 上通过网络 39 项、自动化 10 项、客户端 33 项，共 82 项。测试日志位于 `build/tun-full/`。模拟系统代理和 TUN 之间切换四次只启动一次授权助手，验证过网络状态变化、异常退出、策略重载期间的 DNS 端口归属、三种协议栈配置解析、两份真实内核的回环转发与 Fake-IP 域名还原。测试前后系统代理摘要一致。
- 本轮仍需独立环境核验管理员弹窗次数、utun 路由、DNS 优先级和恢复、睡眠与切网。TUN 与应用分流、Firefox 绑定保持互斥。未签 Developer ID，未公证。

## 0.3.4 本地 TUN 修复（历史）

按用户要求暂停 GitHub 发布和旧版清理。普通版保持 `build/mac033/RelayHarbor.app`。手动测试用 `build/tun-lab-fix/RelayHarbor-TUN.app`，标题为「RelayHarbor 0.3.4 · TUN 测试」，构建号 10。默认手动代理，断开时选 TUN 后通过连接开关启动。普通版和测试版共用存档和锁，不可同时运行。

先读 [TUN 操作说明](README.md#手动测试-tun) 和 [构建说明](standalone/README.md#034-本地-tun-测试构建)。0.3.3 测试包在 macOS 27 缺 IPv6 路由时误报「未找到 IPv4 出口」。0.3.4 修正路由解析和连接后的持续核验。只读检查确认默认和四条 IPv4 路由均走 en0，两条 IPv6 均缺失。仅在测试进程模拟系统代理已关闭，使用实机路由通过预检。真实提权、utun 接管、睡眠及动态切网、路由恢复待独立环境实测。未经验证不得标为正式可用。

## 0.3.3 本地开发包

- 当前包在 `build/mac033/RelayHarbor.app`。本轮未替换正在使用的 0.3.2。先断开，从菜单栏完全退出旧版，再打开新包。复测用 `app=build/mac033/RelayHarbor.app`，重建时另选空闲目录。
- [连接操作](standalone/backend.py) 中，用户选择「系统代理」再开开关即确认接管。系统代理不再向 UI 返回待确认状态。首次授权仍由 macOS 处理，同一助手存活时复用。真实提权和写入仍需独立环境验证。
- [手动测速](standalone/automation.py) 在后台执行，状态字段为 `speedTotal` 和 `speedDone`，使用 `cancel-speed` 单独取消。[界面](standalone/ClientModel.swift) 持续接收结果。切换、断开时撤销任务。模拟慢节点的回归见 [test_speed_progress_and_interruption](standalone/test.py)。

### 0.3.3 验证结果

macOS 27.0 arm64 的隔离测试通过 65 项，其中自动化 10 项、网络 22 项、独立版 33 项。系统代理摘要在测试前后保持一致。模拟授权下，一条连接命令完成接管，连续三轮开关仅启动一次助手。没有在日常网络上触发真实管理员授权或写入代理。

已连接时测 21 个故意不响应的回环节点，0.3.2 用时 60.14 秒，0.3.3 用时 16.32 秒，启动命令耗时 0.03 秒。测试日志在 `build/mac033/`。仅反映本机模拟超时场景。

`build/RelayHarbor-0.3.3-macOS-arm64.zip` 解压后严格签名验证通过，SHA-256 为 `0699a34378d1c1853965b96717f127588809be917878d202798aa138817fbde2`。本地临时签名，未公证。相对 `f2ca75a` 的完整工作区补丁为 `build/RelayHarbor-0.3.3-source.patch`。

## 0.3.2 历史开发包

- 使用 `build/mac032/RelayHarbor.app`，旧版 `build/RelayHarbor.app` 未替换。先在旧版断开并从菜单栏完全退出。两版共享存档。核对窗口标题，0.3.0 仍会在地图上显示固定的「住宅 · 待定位」占位点。
- [network.py](standalone/network.py) 与 [system_proxy.swift](standalone/system_proxy.swift) 改用进程级临时授权助手。断开时恢复代理并等待回执，退出时结束助手。拒绝授权不能写入系统代理。异常退出后仍须检查恢复记录。详细机制及测试范围见[独立版说明](standalone/README.md)。
- [dashboard.py](standalone/dashboard.py) 用 `_exit_path` 匹配 IPinfo 的具体连接。检查 `viaNode`、`residential`、`direct` 和 `coords`。地图按当前路径取景，未知位置留空，候选节点不画连线。首页结合手动检测、住宅全程延迟和本次住宅出口核验显示状态。只有 IP 查询归属明确时才显示住宅出口，手动检测失败优先提示。
- 复测沿用下方离线命令，改用 `app=build/mac032/RelayHarbor.app` 或新的独立输出目录。真实管理员授权弹窗、系统代理写入及公网 IPinfo 尚未实测，不在用户日常环境上做接管试验。

### 0.3.2 本地验证

macOS 27.0 arm64 隔离回归 64 项通过，独立版 32 项、网络 22 项、自动化 10 项。三组测试前后的系统代理摘要一致。模拟助手连续接管及恢复三次只调用一次授权入口。Mihomo 和 Xray 回环 HTTPS 均验过重连后的住宅查询。日志及示例地图 `portland.png` 在 `build/mac032/`。

本地临时签名压缩包 `build/RelayHarbor-0.3.2-macOS-arm64.zip` 解压后通过严格签名检查，SHA-256 为 `3c675a16c3e8d83789a9a9400e2047cd1192d4b99eb240472bd660bd606521a0`。源码补丁 `build/RelayHarbor-0.3.2-source.patch` 适用于干净的 `f2ca75a`，包含之前的共享兼容改动。当前工作区已经包含全部修改。

## 0.3.1 历史交接

目标是让独立 Mac 客户端的界面和行为尽量跟随 Windows 1.0。用户本轮最关心地图能自动反映出口变化，尤其是开启代理和开关住宅时。另一个重点是保护原有联网环境。本轮开发使用临时目录、回环代理、测试密钥和本地证书，未改用户的网络服务、登录钥匙串、订阅和已安装副本。

- 工作分支为 `main`，基准为 `f2ca75a`。开发成果在本地工作区，未提交或推送。先运行 `git status --short --branch --untracked-files=all`。基准只跟踪了独立版目录中的 README，单独复制 git diff 或重新拉取远端会遗漏 Swift、Python、C、测试、构建脚本及截图。交接时保留完整工作区。
- `backup/macos-021-55b9e67` 和两份旧工作区 stash 用于追溯早期版本。保留这些记录，不要直接覆盖当前工作区。旧版在 [legacy](legacy/README.md)，本轮开发在 [standalone](standalone/README.md)。
- 对齐要求见 [平台同步清单](../docs/platform-sync.md)，操作路径见 [Mac 使用指南](README.md)。当前为 Apple Silicon 本地签名测试版，尚未发布，未做 Developer ID 签名和公证。
- 可运行包位于仓库根目录下的 `build/RelayHarbor.app`。旧包和新包共用加密存档、钥匙串和独占锁。普通启动会读取真实配置并可能自动联网，做回归时只运行下文的隔离命令。

## 代码入口

| 需要修改的内容 | 文件与职责 |
| --- | --- |
| 首页、菜单栏、设置 | [RelayHarbor.swift](standalone/RelayHarbor.swift) 负责窗口、操作入口和唤醒通知。[HomeConsole.swift](standalone/HomeConsole.swift) 显示 IP、检测时间、遮挡与前后对比。[Tools.swift](standalone/Tools.swift) 提供自动检测开关。 |
| 地图 | [AtlasMap.swift](standalone/AtlasMap.swift) 的 observation 将 IPinfo 的纬度、经度转成 AtlasSite。Projection 同时容纳出口和节点，优先放置实测标签，再排节点标签。同城的原网络和出口仍是两个观测点。 |
| 前后台通信 | [ClientModel.swift](standalone/ClientModel.swift) 启动随包 Python 后台，按行交换 JSON。每约 2 秒发 status，连接期间关闭窗口仍会检查。NWPathMonitor 和唤醒通知在下次可用的 status 合并发送 networkChanged。 |
| 连接与任务 | [backend.py](standalone/backend.py) 的 Client.handle 串行执行命令，前后调用 [automation.py](standalone/automation.py) 的 before 和 after。tick 在命令线程接收结果，IP、延迟、节点健康检查各自独立。 |
| 查询归属 | [dashboard.py](standalone/dashboard.py) 分开处理原网络和连接后查询。连接后经核验的自有 Mihomo 回环端口发 HTTPS CONNECT。_via_home 按源地址、源端口、入站端口、目标域名和端口比对活动连接，再匹配住宅链路。解析共用 [Windows parse_ip](../windows/dashboard_probe.py)。 |
| 策略与系统边界 | [core.py](standalone/core.py) 管理内核与监听归属。[ingress.py](standalone/ingress.py)、[bridge.py](standalone/bridge.py) 和 [browser.py](standalone/browser.py) 处理应用、Xray 及 Firefox 入口。[network.py](standalone/network.py) 和 [system_proxy.swift](standalone/system_proxy.swift) 负责接管与恢复。 |

## 出口状态如何变化

| 场景 | 期望行为 |
| --- | --- |
| 初次连接或断开后重连 | 默认启用自动检测。连接开关旁提示 IPinfo 可见原网络公网 IP。启动内核前直接查询一次，最多等待 3.5 秒。超时继续连接。连接后经当前规则重新查询，原网络结果留在 origin。 |
| 换节点、固定前置、模式、订阅，导入或刷新，开启、复测、关闭住宅 | 已连接时先测旧路径，操作后再测当前路径。同一节点复选也会重测。自动换线走相同流程。未连接时保存住宅配置不会建立常驻出口，连接时才显示出口。 |
| 内核自动组变化、确认系统接管、切网恢复、唤醒 | 使用近期成功观测作为对比，清掉旧出口，重新查询。origin 始终代表连接前的网络。 |
| 同一线路轮换 IP | 成功后约 60 秒复查。只在发现不同地址时推进轮换对比。两次采样之间的短暂变化可能漏掉。没有服务商推送。 |
| 超时或出错 | 失败后约 5、15、60 秒重试，后续保持 60 秒。间隔会受状态轮询和忙碌命令影响。失败不改节点、不触发直连补查。切换期间被取消的作业即使晚返回也不得写回。 |
| 关闭自动检测或断开 | 清除本次 IP 观测并取消作业。关闭自动检测后仍可在已连接时手动查询。重新开启立即按现有规则测，不补发原网络直连请求。 |

排查时依次看 `ipPending`、`dashboard.ip.status`、`at`、`coords`、`residential`、`previous` 和 `origin`。现场分享只保留脱敏信息。规则可能让 IPinfo 直连或拒绝访问，只有核验本次请求经过住宅才标记「住宅出口」。住宅页的「住宅待测」对应单独的链路健康检查。节点位置来自离线地名，实测点来自 IPinfo 城市坐标，无坐标时省略。应用分流和活跃连接页不套用默认线路的实测点。

## 从仓库根目录复测

本机验证环境为 macOS 27.0（26A428）、arm64、系统 Python 3.9.6。使用 Apple 命令行工具和已有的 Mihomo 1.19.35、Xray 26.11.9 及离线地理库。下列路径是本次构建来源，其他机器的路径和摘要按[构建说明](standalone/README.md)核对。测试从应用包加载代码，改动源码后必须重建。单独输出到 build/check 可保留原有包。

```sh
set -e
mkdir -p build/check
app=build/check/RelayHarbor.app
/usr/sbin/scutil --proxy | shasum -a 256 > build/check/proxy-before
bash macos/standalone/build.sh \
  --core '/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo' \
  --sha256 1242e5816e0a6d07459fe1f26d0c6ded8ed4b464cf120b818b9ef39c55f913c5 \
  --xray '/Applications/v2rayN.app/Contents/MacOS/bin/xray/xray' \
  --output "$app"
codesign --verify --strict "$app"
for suite in test_automation test_network test; do
  /usr/bin/python3 -B -S "macos/standalone/$suite.py" "$app" -v
  /usr/sbin/scutil --proxy | shasum -a 256 | cmp - build/check/proxy-before
done
```

仅复查 IP 时，构建后执行以下两条命令。

```sh
/usr/bin/python3 -B -S macos/standalone/test_automation.py "$app" -v -k ip
/usr/bin/python3 -B -S macos/standalone/test.py "$app" -v Standalone.test_automatic_ip_through_residential
```

## 0.3.1 验收结果

三组共 58 项通过，测试前后的系统代理摘要一致。日志位于本地 `build/mac031/`。测试会打开临时 AppKit 窗口，需要图形会话。

| 测试 | 结果与证据 |
| --- | --- |
| [test_automation.py](standalone/test_automation.py) | 9 项通过。模拟前置失败、同节点复选、自动组变化、后台轮换、网络事件、延迟返回、手动检测和关闭开关。 |
| [test_network.py](standalone/test_network.py) | 19 项通过。模拟网络服务、授权与路由，验证回环双内核。 |
| [test.py](standalone/test.py) | 30 项通过。新增的住宅路径用例模拟原网络，另用两个回环 HTTPS 服务，经真实 Mihomo 串起普通代理 → 住宅 → 普通代理，收到普通 3 次、住宅 2 次 IP 请求。核对了城市坐标、切换前后地址和住宅标记。 |

[浅色](standalone/screenshots/light.png)、[深色](standalone/screenshots/dark.png)、[窄窗口](standalone/screenshots/narrow.png) 均为隔离副本注入示例 IP 结果的界面预览。正式包没有注入数据。上轮为兼容 Mac 修改过 Windows 共享模块，包括离线地理库、订阅解析、Firefox 锁和 Darwin 套接字。全仓回归仍有在基准可复现的 Windows 问题，详见[跨平台回归](standalone/README.md#跨平台回归)。本轮地图改动只跑了 Mac 三组。

## 交付与回退

- 可移交的运行包为 `build/RelayHarbor-0.3.1-macOS-arm64.zip`，SHA-256 为 `c120c15c94c28b73e14154ffedc6f41ec5a74fad4dba2935c3a44b8a8af0389a`。解压后已通过 codesign 严格验证。重新构建会改变签名或文件时间，摘要只对应本次产物。
- 另存的 `build/RelayHarbor-0.3.1-source.patch` 包含相对基准的工作区源码、文档和截图。若移交至其他机器，可在干净的 `f2ca75a` 副本中先用 `git apply --check` 检查，再用 `git apply` 应用该文件。当前工作区已经包含这些修改。补丁不含内核、地理库、应用包和个人存档。
- 仓库里的 0.3.0 已留在 `build/mac031/RelayHarbor-0.3.0.app`，同时保留原 ZIP。回退前先断开，从菜单栏完全退出，再打开旧包。保留 `~/Library/Application Support/RelayHarbor/Standalone/catalog.sealed` 和钥匙串条目。不要同时运行两个版本或停止其他代理客户端。
- 历史断网原因没有定论。后续若出现联网异常，先核对接管模式、待确认状态和「诊断」提示，从本应用断开并核验原有设置。若有第三方后续更改，保留该更改。避免全局关闭代理、改 DNS、删路由或卸载旧服务。

## 下一轮建议

1. 在获准的独立测试环境核实公网 IPinfo、住宅规则下的直连和拒绝、服务商地址轮换及限流行为。重点看检测时间是否更新、规则是否正确、同城变更是否仍提示 IP 变化。
2. 在独立设备验证睡眠唤醒、Wi-Fi 与有线网络切换，以及慢请求期间连续换线。当前测试覆盖后台事件处理，未实测 macOS 真实切网通知。在系统代理接管、VPN 共存和异常退出测试前准备好与被测设备独立的联网手段。
3. TUN 仍未开放。真实授权、utun、路由恢复、Intel、真实 Firefox 配置和迁移停服未验收。按[平台同步清单](../docs/platform-sync.md)逐项完成再评估发布。
