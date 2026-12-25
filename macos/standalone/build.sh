#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."

tun_lab=0
release=0
output=''
geo=''
xray=''
binary=''
digest=''
while (($#)); do
    case "$1" in
        --release) release=1; tun_lab=1; shift ;;
        --tun-lab) tun_lab=1; shift ;;
        --xray) xray="$2"; shift 2 ;;
        --core) binary="$2"; shift 2 ;;
        --sha256) digest="$2"; shift 2 ;;
        --geo-dir) geo="$2"; shift 2 ;;
        --output) output="$2"; shift 2 ;;
        *) printf 'Usage: %s [--release|--tun-lab] [--core PATH --sha256 DIGEST] [--xray PATH] [--geo-dir DIR] [--output PATH.app]\n' "$0" >&2; exit 2 ;;
    esac
done
if [[ -n "$xray" || -n "$binary" || -n "$digest" ]]; then
    [[ -f "$binary" && "$digest" =~ ^[0-9a-f]{64}$ ]] || {
        printf 'Provide a local Mihomo executable and its lowercase SHA-256.\n' >&2
        exit 2
    }
fi

case "$(uname -m)" in
    arm64|x86_64) architecture="$(uname -m)" ;;
    *) printf 'Unsupported build architecture.\n' >&2; exit 2 ;;
esac
if ((tun_lab)); then
    [[ -n "$binary" && "$architecture" == arm64 ]] || {
        printf 'The local TUN lab needs a pinned arm64 Mihomo.\n' >&2
        exit 2
    }
    if ((release)) && [[ -z "$output" ]]; then output="$PWD/build/acceptance/macos/1.0.5.noindex/RelayHarbor.app"; fi
    if [[ -z "$output" ]]; then output="$PWD/build/tun-lab/RelayHarbor-TUN.app"; fi
fi
if [[ -z "$output" ]]; then
    output="$PWD/build/RelayHarbor.app"
fi
parent="$(dirname "$output")"
mkdir -p "$parent"
stage="$(mktemp -d "$parent/.relayharbor-build.XXXXXX")"
trap '/usr/bin/python3 -I -B -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$stage"' EXIT
app="$stage/RelayHarbor.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources/engine"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.relayharbor.standalone</string>
<key>CFBundleName</key><string>RelayHarbor</string>
<key>CFBundleExecutable</key><string>RelayHarbor</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.3.3</string>
<key>CFBundleIconFile</key><string>RelayHarbor.icns</string>
<key>CFBundleVersion</key><string>8</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST

if ((tun_lab)); then
    /usr/bin/plutil -insert RelayHarborTUNLab -bool YES "$app/Contents/Info.plist"
    /usr/bin/plutil -replace CFBundleShortVersionString -string 0.3.11 "$app/Contents/Info.plist"
    /usr/bin/plutil -replace CFBundleVersion -string 17 "$app/Contents/Info.plist"
fi
if ((release)); then
    /usr/bin/plutil -insert RelayHarborRelease -bool YES "$app/Contents/Info.plist"
    /usr/bin/plutil -replace CFBundleShortVersionString -string 1.0.5 "$app/Contents/Info.plist"
    /usr/bin/plutil -replace CFBundleVersion -string 23 "$app/Contents/Info.plist"
    cp macos/{NOTICE.md,COPYING} "$resources/"
fi
/usr/bin/python3 -I -B -S macos/standalone/icons.py "$resources"
if [[ -n "$binary" ]]; then
    if ((tun_lab)); then
        bash macos/standalone/tunadapter/build.sh "$resources/tun-lease"
        codesign --force --sign - "$resources/tun-lease"
    fi
    xcrun swiftc -target "$architecture-apple-macosx13.0" -O macos/standalone/system_proxy.swift -o "$resources/system-proxy"
    codesign --force --sign - "$resources/system-proxy"
fi
xcrun clang -std=c11 -D_DARWIN_C_SOURCE -Wall -Wextra -Werror -O2 -mmacosx-version-min=13.0 \
    macos/standalone/sockets.c -o "$resources/check-socket"
mkdir -p "$app/Contents/Frameworks"
xcrun clang -std=c11 -D_DARWIN_C_SOURCE -Wall -Wextra -Werror -O2 -mmacosx-version-min=13.0 \
    -dynamiclib -install_name @rpath/SocketOwner.dylib macos/standalone/socket_owner.c \
    -o "$app/Contents/Frameworks/SocketOwner.dylib"
codesign --force --sign - "$app/Contents/Frameworks/SocketOwner.dylib"
xcrun swiftc -target "$architecture-apple-macosx13.0" -O \
    macos/standalone/ClientModel.swift macos/standalone/{HelperChannel,Tools,Theme,AtlasMap,ApplicationCatalog,HomeConsole,RelayHarbor}.swift \
    -o "$app/Contents/MacOS/RelayHarbor"
xcrun swiftc -target "$architecture-apple-macosx13.0" -O macos/standalone/vault.swift \
    -o "$resources/catalog-vault"
cp macos/standalone/{backend,network,core,lease,catalog,dashboard,ingress,browser,recovery,bridge,automation,app_updates}.py "$resources/"
if [[ -n "$binary" ]]; then
    if ((tun_lab)); then
        sed -i '' 's/^TUN_LAB = False$/TUN_LAB = True/' "$resources/backend.py"
        grep -qx 'TUN_LAB = True' "$resources/backend.py"
    fi
    lease=''
    if ((tun_lab)); then
        read -r lease ignored < <(/usr/bin/shasum -a 256 "$resources/tun-lease")
    fi
    read -r proxy ignored < <(/usr/bin/shasum -a 256 "$resources/system-proxy")
    sed -i '' "s/@PROXY_SHA@/$proxy/;s/@LEASE_SHA@/$lease/;s/@CORE_SHA@/$digest/" "$resources/network.py"
fi
cp windows/{config_model,subscription_links,subscription_fetch,subscriptions,routing,core_api,core_host,residential_policy,subscription_policy,dashboard_probe,diagnostics,xray_home,https_trust,firefox_binding,firefox_gate,strict}.py \
    shared/{control,browser_proxy}.py "$resources/engine/"
mkdir "$resources/engine/rh_pyyaml"
cp windows/rh_pyyaml/*.py windows/rh_pyyaml/{LICENSE,NOTICE.md} "$resources/engine/rh_pyyaml/"
/usr/bin/python3 -I -B - "$resources/atlas-geography.json" <<'PYMAP'
import json
from pathlib import Path
import re
import sys

source = Path('windows/WorldMap.cs').read_text(encoding='utf-8')
outline = re.search(r'Outline\s*=\s*@"([\s\S]+?)";', source).group(1)
land = []
for line in outline.strip().splitlines():
    values = list(map(float, line.split()))
    land.append(list(zip(values[::2], values[1::2])))
sites = [{'longitude': float(lon), 'latitude': float(lat), 'aliases': names.split('|')}
         for lon, lat, names in re.findall(r'new Site\((-?[\d.]+),(-?[\d.]+),"([^"]+)"\)', source)]
if not land or not sites:
    sys.exit('Windows Atlas geography not available.')
Path(sys.argv[1]).write_text(json.dumps({'land': land, 'sites': sites}), encoding='utf-8')
PYMAP
if [[ -n "$binary" ]]; then
    # The local Verge distribution keeps its databases beside Contents/MacOS.
    # Standalone binaries can use --geo-dir to supply the same pinned snapshots.
    if [[ -z "$geo" ]]; then geo="$(dirname "$binary")/../Resources/resources"; fi
    /usr/bin/python3 -I -B -S - "$resources" "$geo" <<'PYGEO'
from pathlib import Path
import sys
from types import SimpleNamespace

resources, source = (Path(arg).resolve() for arg in sys.argv[1:])
sys.path.insert(0, str(resources / 'engine'))
import config_model
import subscriptions

folder = resources / 'geo'
folder.mkdir()
try:
    subscriptions._stage_geo(SimpleNamespace(directory=folder, geo_directory=source),
                             SimpleNamespace(needs_country=True, needs_sites=True))
except config_model.ConfigError as exc:
    sys.exit(f'{exc} 请用 --geo-dir 指定含匹配文件的目录。当前目录为 {source}')
PYGEO
    if [[ -n "$xray" ]]; then
        cp "$xray" "$resources/xray"
        chmod 700 "$resources/xray"
        /usr/bin/python3 -I -B -S - "$resources" <<'PYXRAY'
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/engine']
import bridge
bridge.verify_binary()
PYXRAY
    fi
    cp "$binary" "$resources/mihomo"
    chmod 700 "$resources/mihomo"
    read -r actual ignored < <(/usr/bin/shasum -a 256 "$resources/mihomo")
    [[ "$actual" == "$digest" ]] || { printf 'Mihomo SHA-256 mismatch.\n' >&2; exit 2; }
    printf '%s\n' "$digest" > "$resources/mihomo.sha256"
    if ((tun_lab)); then
        # Check the native single-core configuration. -t never opens TUN.
        check="$(cd "$stage" && pwd -P)/tun-check"
        mkdir "$check"
        for stack in 0 1 2; do
            for dns in 0 1; do
                /usr/bin/python3 -I -B -S - "$resources" "$stack" "$dns" > "$check/config.yaml" <<'PYTUN'
import json, sys
sys.path.insert(0, sys.argv[1])
import backend, recovery
print(json.dumps(recovery.tun_candidate(12345, vpn_active=False, protected_apps=False,
                                        stack=int(sys.argv[2]), dns=int(sys.argv[3]))))
PYTUN
                /usr/bin/env -i HOME="$check" TMPDIR="$check" PATH=/usr/bin:/bin \
                    "$resources/mihomo" -t -d "$check" -f "$check/config.yaml" > "$check/result" ||
                    { cat "$check/result" >&2; exit 1; }
            done
        done
    fi
fi
codesign --force --sign - "$resources/check-socket"
codesign --force --sign - "$resources/catalog-vault"
# Do not re-sign the supplied core. Its bytes must still match the pinned digest.
codesign --force --options runtime --sign - "$app"
codesign --verify --strict "$app"
/usr/bin/python3 -I -B - "$app" "$output" <<'PY'
from pathlib import Path
import plistlib
import sys

staged, output = map(Path, sys.argv[1:])
backup = staged.with_name('previous.app')
if output.is_symlink() or output.exists():
    try:
        with (output / 'Contents' / 'Info.plist').open('rb') as info:
            valid = not output.is_symlink() and plistlib.load(info)['CFBundleIdentifier'] == 'io.relayharbor.standalone'
    except (OSError, ValueError, KeyError):
        valid = False
    if not valid:
        sys.exit('Will only replace an existing RelayHarbor standalone app.')
    output.rename(backup)
try:
    staged.rename(output)
except OSError:
    if backup.exists():
        backup.rename(output)
    raise
PY
printf '%s\n' "$output"
