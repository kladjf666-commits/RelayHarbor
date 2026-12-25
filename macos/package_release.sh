#!/bin/bash
# Archive an already tested app, then verify the exact bytes extracted from the ZIP.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:-build/acceptance/macos/1.0.1.noindex/RelayHarbor.app}"
plist="$app/Contents/Info.plist"
version="$(/usr/bin/plutil -extract CFBundleShortVersionString raw -o - "$plist")"
[[ "$version" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ && "$(basename "$app")" == RelayHarbor.app ]]
[[ "$(/usr/bin/plutil -extract RelayHarborRelease raw -o - "$plist")" == true ]]
[[ "$(/usr/bin/plutil -extract CFBundleIdentifier raw -o - "$plist")" == io.relayharbor.standalone ]]
for name in mihomo system-proxy tun-lease check-socket catalog-vault; do
    [[ -x "$app/Contents/Resources/$name" ]]
done
/usr/bin/codesign --verify --strict "$app"
out="build/releases/macos/$version"
mkdir -p "$out"
name="RelayHarbor-$version-macOS-arm64.zip"
tmp="$(mktemp -d build/.mac-release.XXXXXXXX)"
trap '/bin/rm -rf -- "$tmp"' EXIT
/usr/bin/ditto -c -k --keepParent --norsrc "$app" "$tmp/$name"
/usr/bin/ditto -x -k "$tmp/$name" "$tmp/unpacked"
/usr/bin/codesign --verify --strict "$tmp/unpacked/RelayHarbor.app"
/usr/bin/diff -qr "$app" "$tmp/unpacked/RelayHarbor.app"
(cd "$tmp" && /usr/bin/shasum -a 256 "$name" >SHA256SUMS.txt)
mv "$tmp/$name" "$tmp/SHA256SUMS.txt" "$out/"
(cd "$out" && /usr/bin/shasum -a 256 -c SHA256SUMS.txt)
