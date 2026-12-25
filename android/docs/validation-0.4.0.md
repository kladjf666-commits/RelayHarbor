# Android 0.4.0 测试版验收记录

包名 `io.relayharbor.app`，versionCode 9，minSdk 29，targetSdk 35。沿用本机测试签名。没有发布到外部渠道。使用 JDK 17、SDK 35、Build Tools 35.0.0、Python 和缓存的 CMFA 2.11.38 组件，运行 `python android/build.py --abi all --test-apks`。主 APK 不含插桩和独立探针。

## 安装和回退

| build/android 中的文件 | SHA-256 |
| --- | --- |
| RelayHarbor-0.4.0-arm64-v8a.apk | `c136eab4e8501e543308f61ecd450b3591ebae356bd2c8ba99f2e67b1fef2ed8` |
| RelayHarbor-0.4.0-x86_64.apk | `349ff55c04cad46d72d6c6a611ea711d60fbc97fe63ae0e2eba8e1c3882ff08b` |

两个包均通过 apksigner 校验，证书 SHA-256 与本地 0.3.3 x86_64 相同，均为 `99772635435900e7886c13f46b7f68e36041926353f62461f18bc329eb44d608`。对同签名安装使用 `adb install -r` 加对应文件路径。不同签名请勿直接卸载旧版。升级前保留订阅源、住宅配置和策略清单。

若要回退，先关闭自动切换、自动测速和出口对比，断开 VPN。模拟器可恢复升级前的快照。Android 通常不允许直接安装更低版本号，真机可用同一密钥将 0.3.3 源码以高于 9 的版本号重新构建后覆盖，旧版不会读取收藏和自动设置。此回退路径未实测。卸载重装会丢失 Keystore 数据、文件授权和设置。

## 实测

仅使用虚构 Alpha、Beta、保留示例网段和宿主回环服务。延迟仅用于验证路径，不能据此推断公网性能。

| 环境 / 用例 | 预期 | 实测 |
| --- | --- | --- |
| JVM / PolicyTest、ImportTest | 校验规则优先级、输入限制、命名和重复导入 | 通过 |
| JVM / WatchTest | 30 秒检查、15 秒复核、120 秒冷却、成功 5 分钟和失败 1 分钟缓存、四色边界 | 通过。模拟 CONNECT 407、TLS 失败、HEAD 403、204、超时以及 WS 101 握手均通过 |
| Android 10 API 29 x86_64 / fresh、web | 无 VPN 授权可收藏、离线测速、HTTPS 导入 | 通过。两节点均为 68 ms，故障节点失败。未创建系统 VPN。测试了 0.3.3 空安装覆盖，未验证 Android 10 活跃 VPN |
| Android 15 API 35 x86_64 / retest | 0.3.3 有数据覆盖，保留两份独立选择、住宅服务器、应用策略、SAF 授权及手动名称 | 升级前后均通过。重复导入 Beta 仅更新该项，Alpha 保持选中。离线 69、69 ms，TestOffline 失败 |
| API 35 / web | 能识别 HTTPS 标题、文件名、用量和节点链接，异常更新恢复旧记录 | 通过。空响应、坏链接、HTML、超过 6 MiB 均拒绝，原快照有效 |
| API 35 / routes | 禁止无凭据回环请求，三个内部用户各走指定路径 | 无凭据 CONNECT 407。前置、住宅、策略 HEAD 分别为 204，71、70、69 ms |
| API 35 / monitor | 原网络、前置、住宅出口按顺序更新，切换清理旧诊断，断开清空 | 本地模拟 IPinfo 依次返回 192.0.2.1、.2、.3。两次前置 72、73 ms，住宅全程均为 70 ms。默认遮挡，日志不含查询所得 IP 或诊断路径。HEAD 403 可辨认。模拟住宅 407 后前置仍成功，独立应用三端点全部阻断 |
| API 35 / watch、guard | 关闭开关不切换，同订阅有可用候选优先切换，无候选不越权，手动优先 | 通过。禁用跨订阅时原订阅保留，三个端点全部阻断。开启后两轮失败才切换到 Beta。手选节点覆盖候选扫描，三端点恢复住宅。插桩缩短等待，生产参数由 JVM 单独验证 |
| API 35 / primary、live | 首页切组或换节点同步改变住宅前置，原规则、全局和仅住宅互相独立 | 通过。原规则得到 DIRECT / BLOCKED / FRONT，规则住宅末项变 RESIDENTIAL。全局下私网例外均直连，原规则应用仍按订阅，住宅关闭或前置故障时仅住宅应用全阻断。坏配置切换回滚成功 |
| API 35 / cancel、interrupt、guard | 取消后不写旧结果，断开期间不提交切换，撤销清理状态 | 通过。模拟 onRevoke 回调后监测对象和探测通道清空。后台、Wi-Fi 开关、短暂熄屏再返回时界面仍显示已连接。连接中强制停止再启动显示未连接，保留 Alpha、TestBackup，未残留测速进程 |
| API 35 / 手机交互 | 文字共用左边距，按钮避开分隔线，可收藏和隐藏失败 | 实际点击星标并隐藏失败后，3 项变 2 项。浅色、深色、320 dp 窄屏均检查。工具页开启自动测速后离线测得 68、69 ms 和失败 |

## 复跑方法

1. 使用专用 Android 模拟器，准备 [本地回显与探针](../BUILD.md)，在不同终端启动 `python android/test/mock.py` 和 `python android/test/https_fixture.py <新的临时目录>`。后者需要 cryptography。它生成短期测试证书，插桩通过参数接收公钥证书，应用不会信任该证书。
2. 在干净设备上安装主包和 check.apk。对 fresh 使用 `-e cert` 传入 [fixture.txt](../test/fixture.txt) 的单行 Base64，运行前请勿预先允许 VPN。fresh 只在空配置中创建合成数据，不测试 SAF。
3. 有数据升级使用另一台模拟器，初始环境见 [早期测试记录](validation-0.3.0.md)。在 0.3.3 中先确认 Alpha、Beta 文件授权与不同节点选择，再覆盖安装主包、check.apk 和 probe.apk。对 web 使用 `-e cert` 传入 HTTPS 夹具生成的 public.txt 文本。其余阶段按下列方式替换 phase。已授权的模拟器上运行 routes、primary、live、monitor、guard、watch、interrupt。每次以报告包含 PASS 且 INSTRUMENTATION_CODE 为 -1 为准。

```sh
adb install -r build/android/RelayHarbor-0.4.0-x86_64.apk
adb install -r build/android/check.apk
adb install -r build/android/probe.apk
adb shell am instrument -w -e phase retest io.relayharbor.check/io.relayharbor.app.DeviceTest
```

## 能力和边界

- 使用 VpnService、Mihomo、应用私有存储、Keystore、用户选择的文档授权和可选通知权限。支持住宅 HTTP、HTTPS、SOCKS5。未集成 Xray。导入协议与限制见[使用说明](../README.md)。
- 当前 JNI 支持选择、查询和组内测速。路径探测使用应用生成的受认证回环入口，按 IN-USER 分离线路，候选在独立进程核验。组内健康检查单节点无效值无法细分失败原因，整组到期显示超时。若内核提前确认本地 CONNECT，远端住宅 407 等错误可能只体现为后续阶段失败，无法保证还原上游响应码。
- 未使用真实订阅、IPinfo 或公网六站进行端到端测试。未实测 ARM64 真机、由其他 VPN 实际替代、真实蜂窝切换、深度休眠、系统低内存回收、日志导出至不同文档提供器。VPN 停止后系统恢复普通网络，应用无法保证共享 UID、系统代发、DNS 和部分 UDP 的归属。

## 模拟器截图

<img src="screenshots/home-0.4.0.png" width="220" alt="浅色首页"> <img src="screenshots/dark-0.4.0.png" width="220" alt="深色首页"> <img src="screenshots/narrow-0.4.0.png" width="198" alt="窄屏连接中">

<img src="screenshots/nodes-0.4.0.png" width="220" alt="节点与收藏"> <img src="screenshots/speed-0.4.0.png" width="220" alt="两条实际测试链路"> <img src="screenshots/map-0.4.0.png" width="220" alt="本地夹具模拟的出口对比">
