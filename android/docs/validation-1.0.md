# Android 1.0 发布记录

适用于 Android 10 及以上。包名 `io.relayharbor.app`，versionCode 10，targetSdk 35。[安装包与校验文件](https://github.com/kladjf666-commits/RelayHarbor/releases/tag/android-1.0) · [构建说明](../BUILD.md) · [组件来源与许可](../NOTICE.md)

使用原有签名，可直接覆盖同签名的 0.3.3 和 0.4.0。不要先卸载，卸载会清除本地配置、密钥和文件授权。回退请参阅[上一轮的回退说明](validation-0.4.0.md#安装和回退)，重新构建旧源码时须使用高于 10 的版本号并保留原签名。

| 文件 | SHA-256 |
| --- | --- |
| RelayHarbor-1.0-arm64-v8a.apk | `4035ceda9b2bb90d8cc95cdee68bccd53e0f0f19b8d0274e54be3ff55d265e40` |
| RelayHarbor-1.0-x86_64.apk | `0abd938461c87003dd1bf40c4b8a4dec458b2147c69b6d6244d9c7206c1b876b` |

两包均由 apksigner 验证。签名证书 SHA-256 为 `99772635435900e7886c13f46b7f68e36041926353f62461f18bc329eb44d608`，与 0.3.3 相同。

## 1.0 发布包实测

通过 `python android/build.py --abi all --test-apks` 构建。使用 [0.4.0 的本地测试方法](validation-0.4.0.md#复跑方法) 和两份模拟订阅。两台模拟器均从 0.4.0 覆盖安装。

| 环境 | 通过项目 |
| --- | --- |
| JDK 17 | PolicyTest、ImportTest、WatchTest，覆盖规则编译、订阅解析、自动切换时序、延迟缓存及诊断 |
| Android 10 x86_64 | fresh、web。未授权 VPN 时的收藏与离线测速、HTTPS 导入、去重及异常更新回滚 |
| Android 15 x86_64 | retest、web。原配置与文档授权保留，HTTPS 与本地订阅可刷新 |
| Android 15 x86_64 | routes、monitor。无认证回环请求返回 407，三个内部路径均为 204。模拟出口按原网络、前置、住宅依次切换，住宅认证失败时仅住宅探针三个请求全部阻断 |
| Android 15 x86_64 | cancel、interrupt、watch。取消后丢弃旧结果，切换中断保留原订阅，同订阅恢复和两轮复核后的跨订阅切换通过 |

使用本地回显服务模拟 IPinfo，截图中的地点和延迟只用于验证路径。ARM64 包已构建并校验签名，尚未进行真机测试。未验证真实蜂窝切换、深度休眠、其他 VPN 实际接管或公网六站诊断。住宅 HTTP、HTTPS 和 SOCKS5 均走 Mihomo，未集成 Xray。VPN 停止后应用无法继续阻断网络。

<img src="screenshots/speed-1.0.png" width="260" alt="链路测速"> <img src="screenshots/map-1.0.png" width="260" alt="模拟出口对比">
