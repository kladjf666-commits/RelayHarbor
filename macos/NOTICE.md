# RelayHarbor for macOS

Release source and build instructions are published at https://github.com/kladjf666-commits/RelayHarbor/tree/mac-1.0.5/macos. The macOS package includes the following components.

- [Mihomo v1.19.35](https://github.com/MetaCubeX/mihomo/tree/v1.19.35), MetaCubeX contributors, GPL-3.0. Original darwin arm64 binary from [Clash Verge Rev 2.6.0](https://github.com/clash-verge-rev/clash-verge-rev/releases/tag/v2.6.0).
- [sing-tun v0.4.30](https://github.com/MetaCubeX/sing-tun/tree/v0.4.30), nekohasekai and contributors, GPL-3.0-or-later. The network adapter source, dependency versions and build script are in macos/standalone/tunadapter. See COPYING and tun-lease-LICENSE.
- [Xray-core v26.11.9](https://github.com/XTLS/Xray-core/tree/v26.11.9), XTLS contributors, [Mozilla Public License 2.0](https://www.mozilla.org/MPL/2.0/). Optional standalone executable for HTTP residential connections outside TUN.
- Country.mmdb and geosite.dat from the Clash Verge Rev distribution. See [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat) and [MaxMind GeoLite2](https://www.maxmind.com).
- Vendored PyYAML license and origin are in engine/rh_pyyaml.
