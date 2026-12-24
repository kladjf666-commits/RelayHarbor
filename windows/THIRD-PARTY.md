# RelayHarbor Windows x64 — third-party components

- **Xray-core v26.12.22**, XTLS contributors, optional separate process for HTTP residential proxies. The unmodified [official Windows x64 archive](https://github.com/XTLS/Xray-core/releases/tag/v26.12.22) contains the license. See [corresponding source](https://github.com/XTLS/Xray-core/tree/v26.12.22) and [MPL 2.0](https://github.com/XTLS/Xray-core/blob/v26.12.22/LICENSE). Archive SHA-256 is 911102b2e68f91e38c44a54081657c25c586a1f4119a809b68e24c2e382a369d.

- **Mihomo v1.19.35**, MetaCubeX and contributors. The unmodified Windows amd64 v1 binary runs as a separate process. See [upstream release](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.35), [corresponding source and build files](https://github.com/MetaCubeX/mihomo/tree/v1.19.35), and [upstream GPLv3 license](https://github.com/MetaCubeX/mihomo/blob/v1.19.35/LICENSE). The distribution includes GPL-3.0.txt. Binary SHA-256 is 91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292.
- **CPython 3.14.7 x64 embedded runtime**, Python Software Foundation and contributors. See runtime/LICENSE.txt in the application folder and [Python source](https://github.com/python/cpython/tree/v3.14.7).
- **PyYAML 6.0.3** pure Python sources. See rh_pyyaml/NOTICE.md and rh_pyyaml/LICENSE.
- **certifi 2026.10.23**, unmodified Mozilla public CA bundle (`cacert.pem`) under MPL 2.0. See [source](https://github.com/certifi/python-certifi/tree/2026.10.23) and certifi-MPL-2.0.txt.
- **WinGet** metadata for the optional installed application catalog, Microsoft Corporation. See [WinGet source](https://github.com/microsoft/winget-cli) and WinGet-MIT.txt.

The ZIP contains the application and a separate licenses folder. It contains no subscription, signing key, GeoIP database or browser configuration.
