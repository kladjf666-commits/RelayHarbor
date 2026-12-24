# 旧版迁移清单

这里保留依赖 Clash Verge 的旧实现。main.m 是 AppKit 面板，Script.js 是 Verge 全局脚本，gateway.py 是原后台，firefox_prefs.py 管理浏览器偏好。旧进程、静态脚本和代理端口都需要在迁移前核对归属。

## 只读盘点

- 用户目录下的 Library/Application Support/Firefox Oregon Relay/browser-switch，含 browser-mode、browser-route.json、旧入口与备份。
- Library/LaunchAgents/local.oregon.browser-switch.plist 和对应的用户 LaunchAgent，原应用及 ~/Applications 下的软链接。
- Clash Verge 的 profiles/Script.js、当前使用的全局脚本及其备份。不要覆盖用户后来编辑的内容。
- 每个 Firefox 配置的代理偏好、受管标记、原值和锁定状态。不要将同一个偏好写到所有配置。

## 迁移和撤销

先在临时账户复制无敏感信息的样例，生成只读预览，列出目标、差异和无法迁移项。用户确认后再备份，按归属停用对应的旧入口，避免新旧进程同时接管。导入新版后逐项回读并验证出口。失败时只撤销本次更改，保留外部变更与旧备份，能够重新启用原入口。

可在 Mac 的仓库根目录执行 `bash macos/legacy/build.sh` 构建旧面板，输出位于 build/住宅 IP 助手.app。用 `node tests/rules.js` 和 `bash tests/macos.sh` 验证旧版。install.sh 会改写 Verge 脚本、安装后台并重新加载 LaunchAgent，不要用作构建、自动迁移或测试命令。
