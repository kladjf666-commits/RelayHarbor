# RelayHarbor for Android

The Android module is distributed under GNU GPL version 3. See COPYING. The Java implementation and platform integration are specific to RelayHarbor. The native ABI declarations and callback adapters implement the interface of Clash Meta for Android.

- Clash Meta for Android v2.11.38, MetaCubeX and contributors, GPL-3.0. Only unmodified libbridge.so, libclash.so and the listed geodata are extracted from the [official APKs](https://github.com/MetaCubeX/ClashMetaForAndroid/releases/tag/v2.11.38). [Corresponding source and build scripts](https://github.com/MetaCubeX/ClashMetaForAndroid/tree/v2.11.38). [Mihomo submodule](https://github.com/MetaCubeX/mihomo/tree/af0c8cd6fe314e01cad8bb6bfbe3df717262a1a0).
- geoip.metadb, geosite.dat and ASN.mmdb are supplied by [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat) via those APKs. This product includes GeoLite2 data created by MaxMind, available from https://www.maxmind.com.
- [SnakeYAML 2.4](https://bitbucket.org/snakeyaml/snakeyaml), SnakeYAML authors, [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).
- The Java bridge uses small standalone callback declarations. No Kotlin runtime is bundled.

Local test builds are signed with a local debug key. Before redistribution provide the complete corresponding source for the build, including native dependencies, and required third-party notices.
