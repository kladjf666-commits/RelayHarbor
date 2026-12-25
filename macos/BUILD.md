# Mac1.0.5 发布构建与验收

使用 Apple Silicon Mac、Apple Command Line Tools（Swift、clang 与系统 Python 3.9+）和 Go。当前离线构建使用 Go 1.26.12。先在本机准备 [Mihomo](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.35)、[Xray](https://github.com/XTLS/Xray-core/releases/tag/v26.11.9)、配套地理库，以及 [Go 模块](standalone/tunadapter/go.mod) 的依赖缓存。发布版本所用原始文件和 SHA-256 见[独立版说明](standalone/README.md)。打包过程不下载依赖，也不会访问个人订阅。

复现正式版时请从 `mac-1.0.5` 标签的仓库根目录运行。主分支的 Windows 共享模块可能已更新。可通过环境变量 `GO`、`GOPATH` 和 `GOCACHE` 指定本机工具链与缓存。以下命令使用已安装的应用作为输入，不会启动它们。

```sh
bash macos/standalone/build.sh --release \
  --core '/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo' \
  --sha256 1242e5816e0a6d07459fe1f26d0c6ded8ed4b464cf120b818b9ef39c55f913c5 \
  --xray /Applications/v2rayN.app/Contents/MacOS/bin/xray/xray
app=build/acceptance/macos/1.0.5.noindex/RelayHarbor.app
codesign --verify --strict "$app"
RELAY_TEST_LAUNCHD=1 /usr/bin/python3 -B -S macos/standalone/test_service.py "$app" -v
for suite in test_updates test_network test_automation test; do
  /usr/bin/python3 -B -S "macos/standalone/$suite.py" "$app" -v || exit 1
done
bash macos/package_release.sh "$app"
```

如果内核与数据库分开保存，追加 `--geo-dir` 指定同时包含 Country.mmdb 和 geosite.dat 的本机目录。图形测试需要已登录的桌面。更新检测测试使用临时证书、本机 HTTPS 和隔离的 Mihomo。常规自动化不提权，不写系统代理或路由。真实 utun 测试需单独授权，详见[测试范围](standalone/README.md)。

测试助手的临时 LaunchAgent 仅在当前用户域使用随机标识和测试存储，结束后卸载。省略 `RELAY_TEST_LAUNCHD=1` 可跳过该项。不要用临时启动的测试包接管日常网络。构建完成后保留 ZIP，清理额外的 .app。

## 构建目录

- `build/acceptance/macos/1.0.5.noindex/` 放待验收应用和日志。
- `build/releases/macos/1.0.5/` 只放 `RelayHarbor-1.0.5-macOS-arm64.zip` 和 `SHA256SUMS.txt`。打包脚本会解压、核验签名并逐文件比对。
- GitHub Release 使用标签 `mac-1.0.5` 和标题 `RelayHarbor Mac1.0.5`。将 ZIP、校验文件作为附件，源码与验收说明跟随标签提交。后续更新保持 `mac-数字版本号` 格式，关闭草稿和预发布标记后才向客户端提示。
