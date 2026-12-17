# RelayHarbor · macOS

**待对齐 Windows。** 此目录保留已有的 AppKit 客户端和后台，方便迁移及维护。下一位 macOS 开发 Agent 请先阅读 [开发交接与验收清单](AGENTS.md)，以 [当前 Windows 版本](../windows/README.md) 为功能基准。

在装有本地编译工具的 Mac 上，从仓库根目录运行 `bash macos/build.sh` 可构建现有应用，输出为 `build/住宅 IP 助手.app`。构建不会安装后台。运行 `bash tests/macos.sh` 可用临时目录检查旧版 AppKit 和后台交互。

现有 `install.sh` 属于旧版安装流程，会写入 Verge 脚本、更新用户目录中的后台文件并重新加载 LaunchAgent。已有安装的用户请保留原有配置和备份。不要用它安装 Windows 版或验证新架构。
