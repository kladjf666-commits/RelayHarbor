# Android 0.3.0 测试记录

2026-12-20，Windows 本地离线构建。JDK 17.0.21.1、SDK Platform 35、Build Tools 35.0.0、SnakeYAML 2.4、CMFA 2.11.38。仅使用虚构凭据、官方 Android 15 API 35 x86_64 模拟器和宿主回环端口。ARM64 没有连接真机。

## 版本与产物

包名 `io.relayharbor.app`，versionCode 5。两种 ABI 的新旧 APK 均由 apksigner 验签，签名证书 SHA-256 相同。检查了包内文件名和 classes.dex，未发现私钥文件、测试凭据、测试证书、探针或插桩测试代码。未发布。

| 文件 | SHA-256 |
| --- | --- |
| RelayHarbor-0.3.0-arm64-v8a.apk | `3eac9bccf32a2f28d1acee924cd54571f075d75f33a21e73f2d982a162666ddf` |
| RelayHarbor-0.3.0-x86_64.apk | `2ca6eb133636d24130ae751eb4a6ac304705d9b6db1ef565f3f9f1fa3cd49ce9` |

## 实测

- JVM 的 PolicyTest 和 ImportTest 通过。包括嵌套分流、共享 UID 规则优先级、Base64 和五种链接、IPv6、重名、危险标题、未知协议、过大输入、脚本和客户端控制项过滤、无效规则目标检查。
- 0.2.0 在系统文件选择器导入 Alpha、Beta，设为不同节点和住宅前置，保存住宅服务器与应用策略。在另一台新建模拟器上用最终包直接覆盖并重启系统后，加密记录和两个文件授权均有效。重复添加 Beta 刷新原记录，Alpha 仍为当前项。撤销 Beta 授权后刷新失败，回读原 YAML 一致。
- HTTPS 测试在独立插桩进程生命周期内仅信任临时测试证书，主包没有添加证书或信任例外。编码标题、filename*、用量和到期、重命名后再添加、Base64 YAML、逐行链接通过。空内容、错误节点、HTML、超过 6 MiB 均按原因拒绝并保留原记录。
- 最终包在新模拟器重启后、未授权 VPN 前独立测速得到 80 和 82 ms，未创建系统隧道。复测两个可用节点为 71 和 72 ms，已连接时均为 70 ms，离线节点显示失败。取消后切换订阅未收到过期结果。原生 ABI 只返回分组完成和节点延迟，无法从 65535 推断单个节点失败原因。界面将无有效延迟记为失败，整组超出等待期限记为超时，尚未检测的节点显示未测速。
- 连接中刷新备用项和当前项、切换订阅、向备用项注入非法 SS 加密方式再切换，均用探针验证。失败切换后回读当前 ID 不变，仍走住宅。另用工作队列闸门构造切换请求已提交、应用配置前同时断开的场景，验证服务退出并保留原 ID。测试时调整了回环服务的关闭时序，避免模拟器读完前关闭套接字。
- Wi-Fi 切至模拟蜂窝网络、息屏唤醒、无默认网络后恢复，原规则探针结果一致。强制停止应用后 tun0 消失，重开仍显示原节点。第二个测试 VPN 接管后系统显示新包为 VPN 所有者，RelayHarbor 返回未连接。验证了底部节点面板、流量显示和系统返回键。

| 探针状态 | 39193 | 39194 | 39195 |
| --- | --- | --- | --- |
| 原规则 | DIRECT | BLOCKED | FRONT |
| 住宅规则模式 | DIRECT | BLOCKED | RESIDENTIAL |
| 住宅全局模式，三个目标均属私网 | DIRECT | DIRECT | DIRECT |
| 全局下为探针指定原规则 | DIRECT | BLOCKED | FRONT |
| 仅住宅，住宅开启 | RESIDENTIAL | RESIDENTIAL | RESIDENTIAL |
| 仅住宅，住宅关闭或前置离线 | BLOCKED | BLOCKED | BLOCKED |
| 仅住宅，刷新后、切换失败回滚后、成功切换后 | RESIDENTIAL | RESIDENTIAL | RESIDENTIAL |

## 复跑

仅在独立模拟器上进行。所有依赖由用户自行放置，不运行下载选项。以下命令从仓库根目录执行，adb 指向该模拟器。Python HTTPS 夹具需本地已有 cryptography，本次使用 50.0.2。

1. 运行 `python android/build.py --abi all --test-apks`。在模拟器先安装原签名 0.2.0、build/android/check.apk 和 probe.apk。用 adb push 将 android/test/fixture.txt 分别放到 /sdcard/Download/Alpha.yaml 和 Beta.yaml。先后从文件选择器导入，保持 Alpha 当前，在首页选择 TestBackup。
2. 用下方命令执行 seed。再用 `adb install -r build/android/RelayHarbor-0.3.0-x86_64.apk` 覆盖。启动 `python android/test/mock.py`，在首次 VPN 授权前执行 upgrade 和 cancel。已授权时用 retest 替代 upgrade。
3. 另开终端执行 `python android/test/https_fixture.py build/android-https-test`，指定未使用的临时目录。运行 web 时在 -w 后加入 `-e cert <public.txt中的单行内容>`。证书仅用于这个测试进程。
4. 在模拟器连接并断开一次 VPN，然后分别执行 interrupt 和 live。最后执行 lost，此阶段会释放 Beta 的持久授权。要重复测试，重新选择 Beta 文件。替代 VPN 用例通过 `adb shell am start -n io.relayharbor.probe/.Probe --ez replace true` 启动，仅占用文档示例网段，退出用 `adb shell am force-stop io.relayharbor.probe`。

```sh
adb shell am instrument -w -e phase seed io.relayharbor.check/io.relayharbor.app.DeviceTest
```

将 seed 替换为对应阶段名。成功应包含 PASS 和 INSTRUMENTATION_CODE: -1。

## 尚未验证

没有 ARM64 真机运行、真实服务商或公网出口验证。没有覆盖 OEM 后台策略、低内存系统回收、长时间锁屏、切换提交瞬间进程终止和真实共享 UID 应用。强停测试仅验证强停行为。系统代发、共享 UID、分身、DNS 与 UDP 存在归属边界。系统替代或关闭 VPN 后应用不能继续拦截流量。
