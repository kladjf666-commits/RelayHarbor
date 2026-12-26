# Windows 1.2.4 构建与验证

TUN 验证步骤见 [Windows TUN 验收](../docs/tun-validation.md)。

在 Windows x64 准备 .NET Framework 4 编译器和 Python 3.9 以上版本。按 [组件说明](THIRD-PARTY.md) 放置依赖。

- `build/offline/mihomo/mihomo-windows-amd64-v1.exe` 使用 v1.19.35。
- `build/offline/xray/Xray-windows-64.zip` 使用 v26.12.22 官方原包。
- `build/offline/runtime/` 放入官方 CPython 3.14.7 x64 嵌入包的解压内容，含 python.exe 和 LICENSE.txt。

在仓库根目录使用干净的输出目录运行以下命令。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File windows/build-standalone.ps1 -Test -TestDirectory build/acceptance/windows/1.2.4/ui
python -I -S -B windows/package_release.py --sign
```

正式包和校验文件输出到 `build/releases/windows/1.2.4/`。开发用解压目录为 `build/RelayHarbor-1.2.4/`。测试副本与历史候选版放在 `build/acceptance/windows/1.2.4/`，不能混入正式包。

构建脚本校验 Mihomo、Xray 及证书包。打包脚本核对清单和实际文件、逐项检查哈希并校验 ZIP。保留内部进程互斥标识和配置目录，避免升级时两版同时接管代理。用户操作见 [使用说明](README.md)。

## 发布自动更新

- 1.1.1 及更早版本首次升级到 1.2.4 需要手动安装，1.2 候选版、1.2.1、1.2.2 和 1.2.3 可使用内置更新。以后使用数字标签 `windows-主版本.次版本` 或 `windows-主版本.次版本.补丁号`。测试版使用 GitHub 的 Pre-release 标记和独立的数字版本。客户端按数字大小选择 Windows x64 包，忽略其他平台、草稿和同版本。
- `--sign` 使用发布用户的 Windows 密钥容器 `RelayHarbor.Windows.Release.v1`。仓库里的 `update-public.xml` 只含公钥。构建普通测试包可以省略 `--sign`。没有签名的发行版只能打开发布页查看，无法通过客户端安装。
- 私钥不可导出，换机或删除用户配置前需用旧密钥签发包含下一把公钥的过渡版。若密钥遗失，旧客户端不能信任新签名，需手动升级。不要为常规构建重新初始化密钥。
- 在 GitHub 草稿中同时上传 ZIP、同名的 `.zip.sig` 和 `SHA256SUMS.txt`。核对远端摘要后再发布。每次重新打包都需要重新签名。签名校验覆盖整个 ZIP，更新程序还会核对包内版本、目录和程序版本。
- 运行 `pwsh -NoProfile -File tests/test-updater.ps1` 验证签名、版本选择、代理切换、界面、解压与模拟启动回滚。增加 `-PublicCheck` 会直连 GitHub 的公开发行列表。测试不修改系统代理。
- 自动检查在启动和本机代理就绪后分别执行。两条路径在本次运行中各自计时，成功后间隔 24 小时，失败后间隔 30 分钟。切换路径会取消进行中的请求，暂停的下载由用户继续。自动化环境可以设置进程变量 `RH_NO_UPDATE_CHECK=1`。
- 下载缓存位于 `%LOCALAPPDATA%\RelayHarbor\updates`。更新安装到 `%LOCALAPPDATA%\Programs\RelayHarbor\versions`。只有新程序完成界面加载和后端版本回读后才切换快捷方式。保留上一版，清理仅限清单未变化的更早受管目录。原始手动安装目录和用户配置不参与清理。
