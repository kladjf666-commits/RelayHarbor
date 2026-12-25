# RelayHarbor Mac1.0.1 发布记录

[正式版与校验文件](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/mac-1.0.1) · [使用指南](../README.md) · [构建和测试](../BUILD.md)

应用标识 `io.relayharbor.standalone`，版本 1.0.1，构建号 19。适用于 macOS 13 及以上的 Apple Silicon Mac，依赖 Apple 命令行工具。本地临时签名，已启用加固运行时，未经 Apple 公证。

## 安装包 SHA-256

```text
40655cdd9b22278c5f914ece0228d1f02412767365c21f6816ea1e3fa13e9f1a  RelayHarbor-1.0.1-macOS-arm64.zip
```

## 验证范围

- macOS 27.0 arm64 实机原位升级，核验应用签名、内核和助手校验值。安装包内容与实测应用逐文件一致。包内 NOTICE 的源码链接仍指向 1.0，本版对应[完整源码](https://github.com/kladjf666-commits/RelayHarbor/tree/mac-1.0.1)。
- 在系统代理模式安装网络助手，确认助手空闲退出后可以按需重新启动。HTTP、HTTPS、SOCKS 代理均指向自有 Mihomo 监听的回环端口，授权脚本已退出。用户实测确认开盖亮屏恢复正常，重开应用后不再重复要求管理员密码。
- 共 102 项测试通过，包括网络 50 项、网络助手 4 项、更新检测 5 项、自动化 10 项和客户端 33 项。助手测试覆盖签名不匹配、拒绝授权、重连、异常断开恢复，以及用户域 launchd 按需启动。
- 未独立复测整机重启、其他 macOS 版本或新版助手下的全局 TUN 路由和 DNS。既有 TUN 测试范围见 [Mac1.0 验收记录](validation-1.0.md)。
