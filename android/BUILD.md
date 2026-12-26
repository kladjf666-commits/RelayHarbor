# Android 构建与测试

## 构建

使用 JDK 17、Android SDK Platform 35、Build Tools 35.0.0 和 Python 3.9+。设置 `JAVA_HOME`、`ANDROID_HOME`，在仓库根目录执行以下命令。

```sh
python android/build.py --abi all
python android/build.py --abi arm64-v8a
```

缺少依赖时可以追加 `--fetch` 从官方源下载。在 `build/android-tools/` 缓存经 SHA-256 校验的 SnakeYAML 和 CMFA 官方 APK。只提取 libbridge、libclash 和三份地理数据库。应用界面、Android 服务和策略编译逻辑由本项目实现。构建时运行 JVM 测试、生成本地调试密钥、签名并校验 APK。不要发布本地签名密钥。

## 版本目录

版本号取自 AndroidManifest.xml 中的 versionName。

- `--abi all` 将两个已签名 APK 和 SHA256SUMS.txt 写入 `build/releases/android/<版本号>/`。发布前核对两包签名与上个版本一致。GitHub 使用标签 `android-<版本号>`，只上传这三个文件。
- 单架构构建、独立探针 probe.apk 和插桩 check.apk 放在 `build/acceptance/android/<版本号>/`。单架构构建的校验文件只列出本次生成的 APK。
- 历史验收记录里的 `build/android/` 是旧路径。按上述规则查找对应版本，未发布的 0.4.0 候选包在验收目录。

## 本地验证

`test/PolicyTest.java` 检查策略优先级、嵌套规则、加密代理字段、保留规则和拒绝异常输入。`test/fixture.txt` 只适用于官方 Android 模拟器。将其作为 YAML 导入，在宿主运行 `python android/test/mock.py`，住宅配置使用 HTTP、`10.0.2.2`、端口 `39192`，无认证。

`test/Probe.java` 与 `test/Probe.xml` 是独立测试应用，不打包进主应用。它访问模拟器映射的宿主回环地址，通过 `HarborProbe` 日志记录 39193、39194、39195 三个端口的响应。预期原规则依次为 DIRECT、BLOCKED、FRONT，住宅规则模式下最后一个变为 RESIDENTIAL。「仅住宅 IP」在住宅开启时三个请求均走 RESIDENTIAL，关闭时均为 BLOCKED。测试端只返回标记，不向公网转发。

测试订阅中 TestFront 和 TestBackup 使用本地 204 响应，TestOffline 指向未监听的 39198 端口。连接后点击测速，应显示两个延迟值和一个「失败」。在节点列表与住宅设置弹窗中分别验证系统截图。

构建会同时执行 ImportTest 和 WatchTest，分别验证导入与命名、自动切换时序和本地 HTTP/WS 探测。网络测试不依赖公网。


使用 `python android/build.py --abi all --test-apks` 可额外构建独立的 probe.apk 和 check.apk，仅用于专用模拟器。测试操作、实测结果和未覆盖范围见 [1.1.1 验收记录](docs/validation-1.1.1.md) · [1.1.0 验收记录](docs/validation-1.1.0.md) · [1.0.1 验收记录](docs/validation-1.0.1.md) · [1.0 验收记录](docs/validation-1.0.md) · [0.4.0 验收记录](docs/validation-0.4.0.md)和[早期环境准备](docs/validation-0.3.0.md)。

## 更新检测回归

使用已授权 VPN、已导入测试订阅的专用模拟器，启动 `python android/test/mock.py`，按[插桩说明](docs/validation-0.4.0.md#复跑方法)安装测试 APK。

```sh
adb shell am instrument -w -e phase updates io.relayharbor.check/io.relayharbor.app.DeviceTest
adb shell am instrument -w -e phase updates-direct io.relayharbor.check/io.relayharbor.app.DeviceTest
adb shell am instrument -w -e phase updates-down io.relayharbor.check/io.relayharbor.app.DeviceTest
adb shell am instrument -w -e phase updates-ok io.relayharbor.check/io.relayharbor.app.DeviceTest
```

分别模拟直连失败、代理失败、两路失败和两路成功。回显端口 39193 在测试订阅中默认直连，日志应同时出现 Update DIRECT 和 Update FRONT。检查版本排序、草稿和预发布过滤、分块响应、重连限频、手动检查和关闭开关。updates-ok 将上次成功时间前移到离满 24 小时还剩 1 秒，确认 VPN 持续连接时只重查代理路径。

## 1.1.1 应用内安装回归

先执行 `python android/build.py --abi all --test-apks`。以下插桩仅限可丢弃的 x86_64 模拟器，使用与应用同签名的 check.apk。

- 对已安装的 1.1.1 执行 `adb shell am instrument -w -e phase installer io.relayharbor.check/io.relayharbor.app.DeviceTest`，检查附件、重定向、版本与同版本拒绝。改用 `installer-live` 会从本仓库下载真实 1.1.0 附件，要求 SHA-256 校验通过且旧版被拒绝。此项需要外网，约 35 MB。
- 测试覆盖安装时，在尚未装 1.1.1 的模拟器上运行。先在主机执行 `python android/test/installer_fixture.py`。它只修改临时源码副本，生成 build/acceptance/android/1.1.1/installer-test/emulator-source-only.apk，模拟含新更新逻辑的旧版，禁止分发。测试目录中的 1.1.1 目标包与发布目录一致。
- 将环境变量 RH_TEST_UPDATE 指向测试目录中的 RelayHarbor-1.1.1-x86_64.apk，启动 `python android/test/mock.py`。安装 emulator-source-only.apk 和 check.apk，运行 `installer-seed` 阶段后手动打开应用。首页和工具页应能下载。在测试目录新建空文件 RelayHarbor-1.1.1-x86_64.bad 可模拟错误摘要，移除标记后重试。
- 检查取消、进度、首次允许安装、返回继续、系统取消后复用已验证包、覆盖安装后版本和订阅。直连或 VPN 下的三次请求在测试端应分别全部显示 DIRECT 或 FRONT。

## 多住宅回归

用 1.0.1 在专用模拟器中保留一份旧住宅 HTTP 配置（10.0.2.2 的 39192 端口），按 [原有环境准备](docs/validation-0.4.0.md#复跑方法) 配置 Alpha、Beta 和独立探针。更新主包、check.apk 和 probe.apk 后，启动本地 mock.py。

- `adb shell am instrument -w -e phase homes-offline io.relayharbor.check/io.relayharbor.app.DeviceTest` 检查离线切换、凭据回读、切换订阅和移除。
- 在已授权测试 VPN 的模拟器运行 `adb shell am instrument -w -e phase homes io.relayharbor.check/io.relayharbor.app.DeviceTest`。第二份 HTTP 住宅使用端口 39196。三个探针请求应同时从 RESIDENTIAL 变为 BACKUP，切回后恢复，模拟配置加载失败后仍为 RESIDENTIAL。
