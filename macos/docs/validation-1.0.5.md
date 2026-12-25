# RelayHarbor Mac1.0.5 发布记录

[正式版与校验文件](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/mac-1.0.5) · [使用指南](../README.md) · [构建和测试](../BUILD.md)

版本 1.0.5，构建号 23，应用标识 `io.relayharbor.standalone`。适用于 macOS 13 及以上的 Apple Silicon Mac，依赖 Apple 命令行工具。本地签名，未经 Apple 公证。升级后首次使用系统代理或 TUN 时需要管理员授权更新助手。

## 安装包 SHA-256

```text
d174b403005c154bd6750bd46e4c4e8e66f281528bc0a8e9ec9900e0565ee267  RelayHarbor-1.0.5-macOS-arm64.zip
```

## 验证范围

- 在 macOS 27.0 arm64 上原位替换并启动，系统代理设置保持不变。通过签名校验，安装包内 89 个文件与本机应用逐一比对一致。包内 NOTICE 的源码链接指向上一版，请使用[本版完整源码](https://github.com/kladjf666-commits/RelayHarbor/tree/mac-1.0.5)。
- 117 项测试复测通过，包括客户端 33 项、网络 56 项、自动化 19 项、更新检测 5 项和助手 4 项。覆盖默认选中系统代理且启动保持断开、前置自动选择、首页测速、出口去重和助手重连。
- 对临时配置使用真实 SCPreferences 缓存和模拟锁，覆盖配置过期、占用、拒绝访问和还原时保留外部修改。未使用个人订阅验证公网出口，未对真实系统代理、全局 TUN 路由或 DNS 做写入测试。
- 首轮模拟 TUN 重连时发生一次管道断开。网络测试完整重跑及额外 15 次重连均通过，未能复现，原因未定。未复测其他 macOS 版本。
