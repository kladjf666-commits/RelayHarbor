# Android 1.0.1 发布记录

[正式版与校验文件](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/android-1.0.1) · [使用说明](../README.md) · [构建与更新测试](../BUILD.md#更新检测回归)

包名 `io.relayharbor.app`，versionCode 11，Android 10 及以上。两个架构均已通过 apksigner 验证，签名证书与 [1.0](validation-1.0.md) 相同。1.0 还没有更新检测，需要手动覆盖安装一次。请勿先卸载，卸载会清空本地密钥、设置和文件授权。

## 安装包 SHA-256

```text
b01acdce542de6bbcd96c56ab2b5248d213c28e6c870875537f1ae09e6b11bbe  RelayHarbor-1.0.1-arm64-v8a.apk
32c30ccd1f1dfb8f1c6478e7fc3250cae6f919dddcb35f39166c352d39046247  RelayHarbor-1.0.1-x86_64.apk
```

## 验证范围

- Android 15 x86_64 模拟器覆盖升级后，使用虚构订阅与本地回显服务，验证直连失败、代理失败、两路失败及两路成功。任一路成功都能识别 Android 正式版，忽略 Windows、草稿、预发布及异常标签。两路失败时 VPN 仍可使用。
- 验证当天重连限频、手动检查、禁用自动检查、模拟 24 小时到期后通过代理复查。直接请求 GitHub 公开发布列表的手动检查通过。代理故障测试使用本地服务。
- Android 15 复测订阅迁移、文件授权、住宅阻断及出口对比。Android 10 x86_64 复测未授权 VPN 时的离线测速和收藏。JVM 策略、订阅及探测测试通过。
- 正式 APK 与模拟器测试所用候选构建逐项比对，程序和资源内容一致。尚未实测 ARM64 真机或长时间休眠。更新需用户打开 GitHub 自行下载和安装。
