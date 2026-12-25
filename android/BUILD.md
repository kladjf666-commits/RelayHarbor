# Android 构建与测试

## 构建

使用 JDK 17、Android SDK Platform 35、Build Tools 35.0.0 和 Python 3.9+。设置 `JAVA_HOME`、`ANDROID_HOME`，在仓库根目录执行以下命令。

```sh
python android/build.py --abi all
python android/build.py --abi arm64-v8a
```

缺少依赖时可以追加 `--fetch` 从官方源下载。在 `build/android-tools/` 缓存经 SHA-256 校验的 SnakeYAML 和 CMFA 官方 APK。只提取 libbridge、libclash 和三份地理数据库。应用界面、Android 服务和策略编译逻辑由本项目实现。构建时运行 JVM 测试、生成本地调试密钥、签名并校验 APK。产物在 `build/android/`，不要发布本地签名密钥。

## 本地验证

`test/PolicyTest.java` 检查策略优先级、嵌套规则、加密代理字段、保留规则和拒绝异常输入。`test/fixture.txt` 只适用于官方 Android 模拟器。将其作为 YAML 导入，在宿主运行 `python android/test/mock.py`，住宅配置使用 HTTP、`10.0.2.2`、端口 `39192`，无认证。

`test/Probe.java` 与 `test/Probe.xml` 是独立测试应用，不打包进主应用。它访问模拟器映射的宿主回环地址，通过 `HarborProbe` 日志记录 39193、39194、39195 三个端口的响应。预期原规则依次为 DIRECT、BLOCKED、FRONT，住宅规则模式下最后一个变为 RESIDENTIAL。「仅住宅 IP」在住宅开启时三个请求均走 RESIDENTIAL，关闭时均为 BLOCKED。测试端只返回标记，不向公网转发。

测试订阅中 TestFront 和 TestBackup 使用本地 204 响应，TestOffline 指向未监听的 39198 端口。连接后点击测速，应显示两个延迟值和一个「失败」。在节点列表与住宅设置弹窗中分别验证系统截图。

构建会同时执行 ImportTest 和 WatchTest，分别验证导入与命名、自动切换时序和本地 HTTP/WS 探测。网络测试不依赖公网。


使用 `python android/build.py --abi all --test-apks` 可额外构建独立的 probe.apk 和 check.apk，仅用于专用模拟器。测试操作、实测结果和未覆盖范围见 [1.0 验收记录](docs/validation-1.0.md) · [0.4.0 验收记录](docs/validation-0.4.0.md)和[早期环境准备](docs/validation-0.3.0.md)。
