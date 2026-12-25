# 独立 Mac 客户端

当前版本为 [Mac1.0.5](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/mac-1.0.5)，详细变更见[接手文档](../HANDOFF.md)。

[正式版发布构建](../BUILD.md)使用 `--release`，包含 TUN、住宅、应用分流和[更新检测](app_updates.py)。[发布验收](../docs/validation-1.0.5.md)列出测试范围。下方未加参数的命令仅构建普通开发包。开发交接见 [接手文档](../HANDOFF.md)，用户操作见 [Mac 使用指南](../README.md)。打包脚本只使用本机文件，产物采用本地临时签名。未做 Developer ID 签名、公证或 Intel 实机验证。

## 从仓库根目录构建

需要 Apple Command Line Tools、Swift、clang、`/usr/bin/python3` 3.9+，以及本机架构的 [Mihomo v1.19.35](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.35)。本次验证使用已安装的本机内核副本，以下摘要只对应这份 arm64 可执行文件。其他构建应使用对应来源核验过的 SHA-256。

```sh
bash macos/standalone/build.sh \
  --core '/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo' \
  --xray /Applications/v2rayN.app/Contents/MacOS/bin/xray/xray \
  --sha256 1242e5816e0a6d07459fe1f26d0c6ded8ed4b464cf120b818b9ef39c55f913c5
codesign --verify --strict build/RelayHarbor.app
open build/RelayHarbor.app
```

本次核验的可选 Xray 为本机 v2rayN 内的 Darwin arm64 26.11.9，SHA-256 为 `1b2d5ebe3a4c332203db24b81a052c6d6688a7f80705090f031b7416013ee1b2`。[桥接进程](bridge.py) 只允许该摘要，构建与启动时均检查。本机两段连接分别认证，配置经 stdin 传递。省略 `--xray` 时仍支持 Mihomo 的 HTTP、HTTPS 和 SOCKS5。已存的 Xray 配置不会自动降级。

可将 `--core` 指向其他相同版本的本地可执行文件。不传内核参数只构建界面，建议另加 `--output build/RelayHarbor-UI.app` 保留可连接版本。构建不安装服务，不更改系统代理。运行时依赖 Apple 命令行工具提供的 Python，YAML 解析器随应用打包。

## 应用包内容

普通带内核的构建默认输出 `build/RelayHarbor.app`，内含系统代理助手。`--release` 和 `--tun-lab` 额外打包 sing-tun。启动时保持断开，默认选中系统代理，打开连接开关才会接管。不支持系统接管的会话只提供手动代理。使用 0.1 版或旧 NetworkLab 的用户应先完全退出旧版，两者共用存档与独占锁。

打包脚本从内核所在目录的 `../Resources/resources` 读取 `Country.mmdb` 和 `geosite.dat`，也可用 `--geo-dir DIR` 指定本机目录。两份文件必须匹配 [共享订阅模块](../../windows/subscriptions.py) 的 SHA-256。缺失或校验不符会中止构建，保留已有应用。运行时从应用包按需复制到独立内核的私有目录，预检和提交时再次校验。订阅不能选择数据库路径或更新地址。

从 0.3.9 起，[图形导出工具](icons.py) 将 Windows 独立版 `assets/RelayHarbor-Beacon.ico` 中的 16、32、64、128 和 256 像素 PNG 原样封装成 `RelayHarbor.icns`，供 Finder、Dock、菜单栏和应用窗口使用。旧版兼容工具保留原图标。构建时还从 Windows 的 `Standalone.xaml` 提取含 Beacon 灯塔的 23 个矢量图形，地图读取 Windows 的海岸线和地名。

## 离线验收

```sh
/usr/bin/python3 -B -S macos/standalone/test.py build/RelayHarbor.app -v
/usr/bin/python3 -B -S macos/standalone/test_network.py build/RelayHarbor.app -v
/usr/bin/python3 -B -S macos/standalone/test_automation.py build/RelayHarbor.app -v
node tests/rules.js
bash tests/macos.sh
bash macos/legacy/build.sh
/usr/bin/python3 -B -S -X utf8 -m unittest discover -s tests
```

本地验收分为[独立版](test.py)、[网络专项](test_network.py)和[自动化](test_automation.py)。三组顺序运行，使用真实 macOS 及回环数据，不需要管理员权限。复测要求带内核的应用和可用的图形会话。测试创建临时目录、隔离内核、本地 CA、临时钥匙串、虚构账号和编译出的临时应用。临时 CA 只提供给测试进程，不改系统信任。测试会打开并关闭临时窗口，虚构链接由明确指定的测试应用处理。TUN 配置使用 `mihomo -t` 检查，实际转发测试以独立回环端口替代虚拟网卡。不执行旧版安装脚本。

## 单内核 TUN（0.3.11 起）

从仓库根目录运行上面的构建命令，追加 `--tun-lab --output build/mac0311/RelayHarbor.app`。将三组测试的应用路径同步改为这个包。TUN 构建需要本机 Go 工具链与 [go.mod](tunadapter/go.mod) 中的依赖缓存。可指定 `GO`、`GOPATH` 和 `GOCACHE`，或复用本机已有的 RelayHarbor Android 工具链。构建使用 `GOPROXY=off`、`-mod=readonly`，签名后校验原版 Mihomo 和助手摘要。

- 参考 [Clash Verge Rev 2.6.0 的 use_tun](https://github.com/clash-verge-rev/clash-verge-rev/blob/v2.6.0/crates/clash-verge-config-render/src/tun.rs)，[主内核](core.py) 合并 TUN 和 DNS，启用自动探测出口与可选 Fake-IP。直接使用包内 [Mihomo 1.19.35 的文件描述符入口](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/listener/sing_tun/server.go)。原先的第二个转发内核和本机 SOCKS5 中转已退出运行路径。
- [网卡助手](tunadapter/main.go) 引用 [MetaCubeX sing-tun v0.4.30](https://github.com/MetaCubeX/sing-tun/tree/v0.4.30)（GPL-3.0-or-later，随包附上游许可说明）。[正式配置](tunadapter/routes.go) 由库管理临时 DNS 和自动路由。应用只向管理员进程传入受限的 MTU、DNS 及 IPv6 标志。助手经已核验的本地域套接字交回网卡，Mihomo 以用户身份接收，避免重复写路由。停止或异常退出后释放网卡并检查恢复。
- TUN 模式使用原生 dialer-proxy 连接 HTTP、HTTPS、SOCKS5 住宅。保存的 Xray 选项只在其他模式生效。在线测速与住宅检测复用同一进程。自动切换备用订阅仅在当前订阅连续不可用时，以全拒绝配置预检一批最多 4 个节点，结束后回滚并核验，再决定切换。
- [隔离测试](probe_utun.py) 通过 `-tags probe` 单独编译[受限路由](tunadapter/probe.go)。在请求授权前检查所有生成的路由都在 192.0.2.0/28 内，禁用系统代理写入、系统 DNS 注册与 IPv6。macOS 27 arm64 实机 gVisor、Mixed、System 三种协议栈均在 utun4 验证域名节点测速、UDP DNS、双向 TCP、HTTP 前置经认证 SOCKS5 住宅访问本地 TLS 页面。每轮设备与测试路由均清除，默认路由、系统 DNS 和系统代理未变。见 `build/mac0311/utun-live.log`。之后的进程监督和应用集成改动采用模拟网卡复测。未测全局接管、真实系统 DNS 注册、真实订阅或公网出口。

```sh
app=build/mac0311/RelayHarbor.app
/usr/bin/python3 -I -B -S macos/standalone/probe_utun.py "$app" --check
# 仅用于已获授权的专用网段临时网卡验证
/usr/bin/python3 -I -B -S macos/standalone/probe_utun.py "$app" --live
```

本地包通过严格签名检查。网络专项 50 项、自动化 10 项、客户端 33 项通过。另用 Go 测试核验 sing-tun 的 IPv4、双栈路由和 DNS 地址生成，未写系统设置。

以下记录按当时版本保留。

## 0.3.10 连接中切换与节点解析

使用下方 0.3.5 命令将输出及测试路径改为 `build/mac0310/RelayHarbor.app`。调用 `switch-takeover` 时先验证接管限制，再释放旧接管。手动代理和系统代理之间切换不重载内核。进出 TUN 时保留主进程和端口，重新配置物理出口及 DNS，重新核验规则和选择，清空旧测速结果。失败时尝试恢复旧方式，网络恢复不明则断开。切换存在短暂的接管间隙。

[主内核](core.py) 不再启用订阅中已关闭的 DNS 配置。接管 DNS 时，未启用自定义解析的节点使用接管前记录的上游。启用的订阅 DNS 保留独立解析策略，系统解析引用展开为原上游。住宅检测与备用节点测试继承相同的上游并使用各自的内核。macOS 保留普通代理配置的地址族设置，启用 Fake-IP 后由 TUN 内核还原域名。

[网络专项](test_network.py) 包含接管方式切换和失败恢复、域名节点测速、住宅 HTTPS 实际到达验证。系统服务和路由均为模拟。下方专用网段测试也可改用本版本路径，额外验证两个域名节点在真实 utun 建立前后的延迟测试。节点和 DNS 上游仅在本机回环。实际系统代理写入、全局接管和用户节点未测。

## 0.3.8 原始配置与受限网段实测

使用下方 0.3.5 构建命令，将输出和测试路径替换为 `build/mac038/RelayHarbor.app`。TUN 构建在安装到输出路径前，使用已校验的内核对 `system-proxy tun-plan` 的原始文件执行六次 `-t` 检查。Swift 使用 `.withoutEscapingSlashes`，避免 YAML 读取路由和 DNS 地址时遇到不支持的转义。此包通过签名检查和 85 项常规回归。

[专用网段测试](probe_utun.py)单独运行。`--check` 仅编译、校验配置并启动本机临时主内核。`--live` 需要明确授权，会请求管理员权限，在测试地址空闲时创建临时 utun 并只向其路由文档地址段 192.0.2.0/28。测试助手单独编译，使用 当时的固定路由 和模拟网络偏好存储，禁用 IPv6 与系统 DNS 注册，保留真实监督程序和内核。两个测试文件均不进应用包。

```sh
app=build/mac038/RelayHarbor.app
/usr/bin/python3 -I -B -S macos/standalone/probe_utun.py "$app" --check
# 仅在获得临时网卡和专用网段授权后执行
/usr/bin/python3 -I -B -S macos/standalone/probe_utun.py "$app" --live
```

macOS 27.0 arm64 实测 gVisor、Mixed、System 均创建 utun4。绑定网卡的 UDP 请求将 relayharbor.test 解析为 192.0.2.4。TCP 通过两份内核到达本机 HTTP 测试节点，目标域名还原和双向随机数据均核对成功。每轮关闭后检查网卡列表、测试路由、默认路由、系统 DNS 和代理。未测试全局接管、系统解析器注册、真实订阅或公网。以下记录按当时版本保留。

## 0.3.7 本地启动诊断

复用下方构建命令，输出与测试路径为 `build/mac037/RelayHarbor.app`。普通收包关闭 `recvmsgx`，Mihomo 保留 TUN 转发、Fake-IP 和路由管理。启用 DNS 时，助手在收到内核的 utun 监听事件后用 SystemConfiguration 注册临时解析器，并在内核停止时释放会话。后台核对新接口、路由和临时解析器。只向界面返回受限的网卡名、错误分类、退出码或信号，不写入原始流量日志。测试使用模拟描述符，未更改系统路由和 DNS。

## 0.3.6 本地集成包

复用下方构建命令，将输出及测试路径改为 `build/mac036/RelayHarbor.app`。在「设置 → TUN 高级设置」调整参数，首页直接开关。窗口测试使用临时密钥，不请求系统接管，覆盖 TUN 首页与折叠、展开的设置页。

## 0.3.5 本地集成包

在仓库根目录运行，使用普通包的已校验输入。输出目录与当前旧版分开。请勿在运行中覆盖应用包。

```sh
res="$PWD/build/mac033/RelayHarbor.app/Contents/Resources"
bash macos/standalone/build.sh --core "$res/mihomo" \
  --sha256 1242e5816e0a6d07459fe1f26d0c6ded8ed4b464cf120b818b9ef39c55f913c5 \
  --geo-dir "$res/geo" --xray "$res/xray" --tun-lab --output build/tun-full/RelayHarbor.app
app=build/tun-full/RelayHarbor.app
codesign --verify --strict "$app"
for suite in test_network test_automation test; do
  /usr/bin/python3 -B -S "macos/standalone/$suite.py" "$app" -v || exit 1
done
```

实现对照了 Clash Verge Rev 的 [TUN 配置渲染](https://github.com/clash-verge-rev/clash-verge-rev/blob/main/crates/clash-verge-config-render/src/tun.rs) 和 [服务管理](https://github.com/clash-verge-rev/clash-verge-rev/blob/main/src-tauri/src/core/service.rs)，以及本机 Mihomo v1.19.35 的 [TUN 监听](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/listener/sing_tun/server.go) 和 [sing-tun v0.4.30 的 macOS 实现](https://github.com/MetaCubeX/sing-tun/blob/v0.4.30/tun_darwin.go)。没有安装或调用 Clash Verge 服务。

- [网络会话](network.py) 把经过校验的程序放在 root 私有目录。仅测试包启用 `serve-tun`。系统代理和 TUN 在同一次运行期间共用助手。TUN 请求只传主内核 PID、本机端口、DNS 端口、MTU 和协议栈编号。[助手](system_proxy.swift) 校验范围、生成固定配置。旧监督进程 核验 UID 和监听归属，收到停止、后台断开或主内核退出时回收隧道。
- TUN 的 Fake-IP 域名由本地 SOCKS5 桥交给普通主内核处理。其余 DNS 请求通过主内核的回环 TCP 解析器处理。主内核绑定原物理出口。系统上游在接管前读取，加载全拒绝配置时保留 DNS 监听并拒绝解析。关闭接管时检查原路由和临时 DNS 是否撤销，不修改持久化 DNS。仅在默认网络接口和 DNS 环境下设计，分域 DNS、VPN 共存和网络切换需独立验证。
- 回环 DNS 测试使用无 utun 的单独测试进程模拟支持 IPv6 的环境，核对真实 Fake-IP A 与 AAAA 解析、域名还原及代理端收到的请求。生产内核保留系统 IPv6 能力检查。真实提权和系统网络变更仍需隔离验收。

## 0.3.4 本地 TUN 测试构建

仅在 arm64 和带校验摘要的本地内核上使用。在上面的构建命令中追加 `--tun-lab`，默认输出 `build/tun-lab/RelayHarbor-TUN.app`，测试命令对应替换应用路径。该选项只在暂存副本中开启 `TUN_LAB`，并写入 Info.plist 标识。无参数的普通构建不开放 TUN。使用测试密钥的会话仍不能修改系统网络。

0.3.4 当时追加 `--output build/tun-lab-fix/RelayHarbor-TUN.app`，保留旧测试包。手动操作和限制见 [TUN 测试说明](../README.md#手动测试-tun)。开启前和授权返回后都要核验物理出口，普通内核固定原接口，临时助手运行只转发到本机端口的固定配置。首页显示虚拟接口名及核验通过的协议。此包仅供本地隔离验证，未在日常环境创建虚拟网卡。

macOS 27 上 `route -n get -inet6` 缺少路由时可能返回 0、标准输出为空、标准错误含 `not in table`。仅识别明确的缺失诊断，权限错误和未知输出仍会中止。四个 IPv4 探测地址必须指向同一个新增的 utun 接口。两条 IPv6 路由均指向该接口时按双栈核验。只有接管前后均无 IPv6 路由时允许仅 IPv4。双栈核验通过后丢失 IPv6 或发现分流都会停止接管。断开时按原始记录核验恢复。

## 0.3.3 一键接管和后台测速

本轮输出到 `build/mac033/RelayHarbor.app`。选择系统代理再打开开关即确认接管。后台在同一条连接命令中完成策略加载、端口归属核验、授权和写入核验。失败则断开并保留必要的恢复记录。手动代理不调用授权入口。TUN 仍只用于隔离测试。

[后台测速](automation.py) 用独立任务处理单节点、整组、全部及首页测速。最多同时 6 项，普通节点 4 秒，住宅 6.5 秒。命令线程每次轮询收取已完成结果，界面在测速期间每 0.5 秒轮询，其他时间约 2 秒。取消和切换线路时中止该任务的控制器请求并丢弃未收取结果，保留其他命令的执行能力。离线测速继续使用独立临时内核。

## 0.3.2 授权、住宅状态和地图

本轮独立构建用 `--output build/mac032/RelayHarbor.app`，避免替换运行中的包。测试时将命令中的应用路径也替换为该路径。

- [系统代理助手](system_proxy.swift) 在首次确认时通过系统授权启动。使用 root 私有目录中校验过摘要的副本，校验后台 PID 和 UID，后台核验助手 UID。每次写入前重新保存快照，等普通权限后台持久化恢复记录再提交。还原确认后才删除记录。断开保留空闲助手，完全退出关闭套接字。若后台异常退出，恢复记录可能仍在，使用「修复系统代理」核验。不会安装常驻服务。
- [出口查询](dashboard.py) 将本次连接匹配到住宅前置、普通节点或直连。只用已确认的节点绘制连接。自动测速和实际出口检测分别提供链路及地址证据。[地图回归](test_atlas.swift) 独立编译，覆盖宽窄视图、香港至 Portland 的经度方向、直连及手动检测失败。示例数据不进入正式包。
- 模拟网络服务与回环 HTTPS 测试不涉及真实管理员授权、系统代理写入或公网 IPinfo。实机验收需在独立环境检查一次授权、等待超过 30 秒再断开、反复重连、完全退出和崩溃恢复。

## 0.3.1 出口 IP 与地图验收

macOS 27.0 arm64 上独立版 30 项、网络专项 19 项、自动化 9 项全部通过。系统代理摘要未变化。应用 ZIP 解压后签名验证通过，摘要与回退步骤见[交付与回退](../HANDOFF.md#交付与回退)。

[浅色首页](screenshots/light.png) · [深色首页](screenshots/dark.png) · [窄屏首页](screenshots/narrow.png) 均使用示例 IP 和坐标。

使用 [自动化测试](test_automation.py) 模拟地址轮换、超时重试、同节点复选、换订阅、切网、其他自动组变化和旧请求晚到。[独立版测试](test.py) 的 `test_automatic_ip_through_residential` 将 IPinfo 替换为两台回环 HTTPS 服务，原网络使用模拟返回。真实 Mihomo 在普通代理、住宅、普通代理之间切换，验证五次经内核的查询、前后对比、坐标和住宅归属。未查询公网 IP。

## 0.3.0 Windows 1.0 对齐验收

使用虚构订阅在 macOS 27.0（26A428）arm64 验收。独立版 29 项、网络专项 19 项、自动化 6 项均通过。JavaScript 和旧版 AppKit 回归通过。测试前后系统代理摘要相同。

本地包 `RelayHarbor-0.3.0-macOS-arm64.zip` 解压后通过 `codesign --verify --strict`。本次 ZIP 的 SHA-256 为 `9ce2a927cc91752786c912d12e94c52ae8d7e98ca6d75bac7bfcae86ddc799e1`，重新构建的签名或文件时间戳可能不同。

| 检查 | 期望和本机观测 |
| --- | --- |
| 前置和跨订阅 | 关闭开关保持 A。启用节点切换后 A 连续失败，改用 B，回环响应为 B。B 也失败时保持原订阅。开启跨订阅后先复核、再验证 C，实际响应 C。全部失败保留当前设置。 |
| 住宅 | HTTP 407 与前置失效分别报告。HTTP 通过 Xray 和 Mihomo，HTTPS、SOCKS5 通过 Mihomo。切换节点时验证前置实际收到请求，断开后回收 Xray 和临时目录。 |
| 诊断与过期结果 | 本地 HTTP 403、TLS 失败、WebSocket 握手及日志脱敏。六站调度用模拟结果，IPinfo 使用模拟返回。手动换节点后旧延迟被丢弃，断开清空出口记录。 |
| 迁移 | 临时目录验证预览、旧服务未停拒绝、确认后加密备份和有条件撤销。没有执行真实停服。 |

仅 Apple Silicon 已实测。x86_64 版 Mihomo 未验，Xray 未提供 Intel 摘要。系统代理写入及 TUN 未做真实授权，后者仅供隔离测试。未签 Developer ID、未公证、未发布。回退时先断开并完全退出新版本。若保存了 Xray 配置，先关闭住宅并改回 Mihomo，保留加密存档和原钥匙串，再打开旧包。

## 跨平台回归

使用系统 Python 3.9.6、临时 HOME 和禁止非回环连接的测试进程，对照 `git archive f2ca75a`。干净主线共 368 项，10 项失败、4 项错误、79 项跳过。当前工作区共 369 项，8 项失败、2 项错误、79 项跳过。剩余项在主线上均可复现，涉及 Windows 旧节点记忆、v3 迁移目录、修复命令导入路径和缺失的 Windows 内核。共享订阅字段用例已按编译器的固定测速参数验证，检查源配置无法覆盖这两个值，预检不启用。

## 验收记录

环境为 macOS 27.0（26A428）、Apple Silicon arm64、系统 Python 3.9.6。构建目标为 macOS 13.0，未在 13.0 上验收。

| 模块 | 验证内容 |
| --- | --- |
| [内核](core.py) 与 [后台](backend.py) | 真实回环 A → B → A 响应、错误路径、端口争用、互斥、错误摘要、启动取消、内核及后台崩溃、退出清理、不可信配置拒绝、预检失败回滚 |
| [存档](catalog.py) 与 [钥匙串](vault.swift) | 密文重开、篡改拒绝，隔离钥匙串写入并重新编译辅助程序后读取。生产登录钥匙串未访问 |
| 离线数据库 | 校验原始数据与按需复制的文件。真实内核回环验证 GEOIP 和 GEOSITE 分流、HTTPS 导入、DNS 地理筛选、重启与测速，拒绝损坏文件、符号链接和无效分类 |
| 订阅与测速 | HTTPS 证书拒绝和临时 CA 成功路径、标题及回退、流量、重命名、节点链接、刷新回滚、多订阅选择隔离、单节点及当前组测速、取消与临时内核回收 |
| 住宅代理 | HTTP、HTTPS、SOCKS5 回环出口的 HTTPS 网页请求，域名和 IP 入口，认证拒绝，普通节点故障，双内核转发，多组与默认线路对照，旧配置合并，故障不回退，规则模式的 DIRECT 与 REJECT、全局 TCP 与回环例外 |
| [应用分流](ingress.py) 与 [套接字归属](sockets.c) | 同名同内容的独立程序、包内 Helper、脚本宿主拒绝、路径失效、启动服务打开应用与外部链接、九种策略组合、SOCKS5 UDP 拒绝、刷新与切换时旧连接两端关闭 |
| [Firefox](browser.py) | 两个临时目录、占用锁、专用端口重启、HTTP 与 CONNECT、切换前置撤销旧隧道、解绑恢复受管值并保留其他改动 |
| [恢复](recovery.py) | 旧版住宅记录只读预览，模拟停服状态、加密备份、条件撤销。模拟多个网络服务的代理原值恢复、第三方改动保留。TUN 固定配置语法检查 |
| [系统代理](system_proxy.swift) | 生产助手只读枚举，Swift 同源测试助手使用临时 plist。覆盖多服务恢复、PAC 拒绝、有效代理回读冲突、外部改写、管道断开、助手崩溃、缺失服务重试、损坏记录拒绝 |
| [接管会话](network.py) 与 旧临时助手 | 普通权限测试助手和模拟路由覆盖授权拒绝、通信对端、出口切换、IPv6 路由丢失、断开、内核崩溃和恢复警告。两份真实内核通过 SOCKS5 验证 IPv4 与 IPv6 的 TCP、UDP 回环双向数据，普通内核拒绝规则阻断 IPv4 TCP 与 UDP |
| [AppKit](RelayHarbor.swift) | 应用包启动、界面切页、宽窄窗口、关闭保留连接、菜单栏重新打开和完全退出。地图锚点缩放和地名匹配检查 |

0.2.1 使用临时 HOME 复测全仓 Python 324 项，1 项失败、2 项错误、76 项跳过。订阅字段断言仍要求不含 `tcp-concurrent`，两项需要 Windows 内核的用例缺少可执行文件。JavaScript 和旧版 AppKit 回归通过。

此前全仓 Python 回归以 `55b9e67` 的干净副本为对照。基线 323 项中有 3 项失败、4 项错误、76 项跳过。修复系统 Python 3.9 对空查询串的处理并增加 GEOSITE 测试后，324 项中剩余 2 项失败、2 项错误、76 项跳过。两项失败分别是 Windows 订阅配置字段断言及旧版节点记忆迁移，两个错误来自缺少 Windows 测试内核。旧版 AppKit、脚本和构建通过。

## 0.2.1 住宅检测范围（历史）

0.2.0 在住宅认证被拒绝时仍可显示已连接。离线用例可通过本机 HTTPS 网页复现。0.2.1 在用户点击时用临时内核预检并装入真实代理链，保留全拒绝规则，禁用自动组探测与应用专用监听。测试通过控制器触发 HTTPS 请求，失败时用同一普通节点对照。用户请求始终由原内核处理，预检正常后再提交变更。已开启时重测不切换线路。结果只在当前会话显示，诊断摘要仅包含结果，不复制线路名或住宅地址。

测试用例把检测目标替换为本地 `page.test`，代理服务只转发到回环测试端。HTTPS 代理在加载时需要已初始化的证书环境。预检和正式连接使用同样的两阶段配置加载，避免临时证书尚未生效导致误报。检测结果只反映被测线路与目标，不验证公网出口归属、浏览器系统设置或所有网站。

## 接管边界与清理

- 应用分流启用后，首页端口由后台接收连接。先核对同一条 TCP 连接的客户进程，再把请求送到自有内核的普通、原订阅或仅住宅入口。原订阅规则复制到独立子规则，住宅专用入口使用全局模式的固定节点。不能归属、路径失效或住宅关闭时按策略拒绝。该保护只覆盖首页端口，独立回环入口不构成系统级隔离。
- Firefox 依赖所选目录、受管段和专用入口的核验。未实测真实 Firefox、手动 Dock 或 Finder 点击、外部网络订阅及公网出口。临时应用的启动服务测试不替代上述手工验收。
- 系统代理通过 macOS 管理员授权启动临时助手，助手使用 SystemConfiguration 读写。后台通过私有 Unix 套接字发送本机端口，断开时显式恢复，后台异常退出时通过 EOF 触发恢复。TUN 仅将固定配置与按构建摘要核对的程序复制到 root 私有临时目录。临时助手核对本机内核监听归属与后台进程，普通内核绑定原物理接口。断开后等待辅助进程退出并核对双栈路由，恢复不明时提示检查。未授权执行真实代理写入、提权、utun 接管、路由恢复、动态切网、睡眠唤醒或实际 VPN 共存测试。
- 迁移写入和撤销仅在临时目录测试，未在临时系统账户实测 LaunchAgent 停服。
- 离线测试自动关闭监听并删除临时配置。实际使用后，先退出绑定的 Firefox 配置并解除绑定，再从菜单栏完全退出。可用 `lsof -nP -iTCP:端口 -sTCP:LISTEN` 核对原监听已释放。不要结束其他客户端的内核。重建只替换本程序的应用包，保留用户存档和钥匙串。旧版回退见[迁移清单](../legacy/README.md)。
