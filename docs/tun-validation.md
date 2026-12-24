# Windows TUN 验收

## 实现依据

- [Clash Verge Rev 的 TUN 设置](https://github.com/clash-verge-rev/clash-verge-rev/blob/6f9f9ba0812080bc1bd42f9da487d8e4ac18fd92/src/components/setting/mods/tun-viewer.tsx#L76-L127)提供自动路由、协议栈、MTU、严格路由和 DNS 选项。
- [Mihomo v1.19.35 的 TUN 监听器](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/listener/sing_tun/server.go)及[配置解析](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/config/config.go)负责应用这些参数。[sing-tun v0.4.30 的 Windows 实现](https://github.com/MetaCubeX/sing-tun/blob/v0.4.30/tun_windows.go)负责网卡与路由。

RelayHarbor 把需要提升权限的工作限制在当前会话。管理员进程只启动使用固定配置的 Mihomo，采用 gVisor、MTU 1400、自动路由和本机 SOCKS5 转交。订阅、规则、控制接口与 Xray 留在普通用户进程。每次加载、切换和回滚配置均绑定原出口，回读控制器确认生效。发往 127.0.0.1 的本机 Xray 代理使用 Windows 回环接口，避免被物理网卡绑定阻断。

保留系统 DNS 设置。接管进程使用 `dns-mode: disabled`、`dns-hijack: []`、`strict-route: false`。系统发给局域网 DNS 的查询可能仍走原路径。不保证 DNS 防泄漏，退出后也没有全局断网保护。转交后无法可靠识别原始进程，故应用分流、Firefox 独立绑定与 TUN 互斥。

## 本地回归

使用 [Windows 构建环境](../windows/RELEASE.md) 在仓库根目录运行。使用新目录，保留已发布的包。

```powershell
powershell.exe -NoProfile -File windows/build-standalone.ps1 -Variant TunCheck
$env:RH_STANDALONE_PACKAGE = (Resolve-Path build/RelayHarbor-1.0-TunCheck).Path
python -I -S -B -X utf8 -c "import sys,unittest;sys.path.insert(0,'tests');unittest.main(module=None,argv=['test','test_t12','test_network_watch','test_t09.RealCoreT09.test_udp_no_direct_fallback'])"
& "$env:RH_STANDALONE_PACKAGE\runtime\python.exe" -I -B -S -X utf8 tests/tun_echo.py --interface $InterfaceAlias
```

将 `$InterfaceAlias` 设为实际联网网卡的名称。最后一项通过候选包的 Mihomo 向一次性本机 SOCKS5 回显服务发送随机挑战，核对 TCP IPv4、TCP IPv6、UDP IPv4 和 UDP 53 的 NXDOMAIN 响应。没有启用虚拟网卡，不修改系统代理或路由。

## 虚拟机验收

将候选包解压到独立副本，设置 `$ExtractedCopy` 为包含 RelayHarbor.exe 的目录，`$VmId` 为测试虚拟机的 GUID。运行下列命令。

```powershell
.\tests\build-tun-fixture.ps1 -ExtractedCopy $ExtractedCopy -VmId $VmId -InterfaceAlias $InterfaceAlias
```

脚本编译仅限该虚拟机的独立测试桥，核验清单、两个桥的 SHA-256 及专用路由，然后执行绑定物理出口的本地回显。失败时停止传包。测试桥、摘要与脚本仅用于验收，禁止打入发行包。

把副本复制到测试虚拟机的新目录。在来宾中以该目录为工作目录，运行以下命令并授权。

```powershell
.\runtime\python.exe -I -B -S -X utf8 .\test\tun_echo.py --guest
```

测试桥只为 `192.0.2.77/32` 和 `2001:db8::77/128` 建立测试路由。仅测试桥的子进程允许在无公网 IPv6 时启用虚拟 IPv6。每次发送前核对两个地址的接口及两段 IPv4 默认出口。报告在来宾的 `%TEMP%\RelayHarbor-tun-check.txt`，应包含四项回显和路由恢复成功。遇到失败先看最后完成的阶段。

| 错误码 | 检查项 |
|---|---|
| 5、6、7、8 | 取消授权、就绪前停止、运行中退出、未确认恢复 |
| 20–25 | 管理员令牌、事件、互斥、进程、内核文件和监听端口归属 |
| 26–31 | 出口复核、进程清理、受保护目录、配置、内核启动与网卡就绪 |
| 32–35 | IPv4 出口、残留网卡、其他 VPN、IPv6 出口 |
| 36–40 | 原出口变更、IPv4 路由、IPv6 路由、测试默认出口、网络状态读取 |
| 41 | 测试桥与来宾身份不符 |

子进程原始退出码为 700 加阶段码表示中断后已确认恢复，800 加阶段码表示中断后未确认恢复。客户端分别记录中断和清理状态。

上述结果只覆盖本机和专用测试地址。发布前应在独立测试环境另行验证全量路由、真实住宅出口、IPv6 公网、休眠唤醒、换网、异常终止和断开恢复。检查前后网卡、DNS、系统代理与路由，并确认没有影响其他设备。
