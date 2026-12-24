# Windows 1.0 构建与验证

在 Windows x64 准备 .NET Framework 4 编译器和 Python 3.9 以上版本。按 [组件说明](THIRD-PARTY.md) 放置依赖。

- `build/offline/mihomo/mihomo-windows-amd64-v1.exe` 使用 v1.19.35。
- `build/offline/xray/Xray-windows-64.zip` 使用 v26.12.22 官方原包。
- `build/offline/runtime/` 放入官方 CPython 3.14.7 x64 嵌入包的解压内容，含 python.exe 和 LICENSE.txt。

在仓库根目录使用干净的输出目录运行以下命令。

```powershell
powershell.exe -NoProfile -File windows/build-standalone.ps1 -Test -TestDirectory build/acceptance/Win1
python -I -S -B windows/package_release.py
```

构建脚本校验 Mihomo、Xray 及证书包。打包脚本核对清单和实际文件、逐项检查哈希并校验 ZIP。保留内部进程互斥标识和配置目录，避免升级时两版同时接管代理。用户操作见 [使用说明](README.md)。
