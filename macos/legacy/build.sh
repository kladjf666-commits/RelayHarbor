#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
app="$PWD/../../build/住宅 IP 助手.app"
mkdir -p "$app/Contents/MacOS"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.relayharbor.ResidentialHelper</string>
<key>CFBundleExecutable</key><string>ClashPanel</string>
<key>CFBundleIconFile</key><string>RelayHarbor.icns</string>
<key>CFBundleName</key><string>住宅 IP 助手</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>4</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
clang -fobjc-arc -fblocks -framework Cocoa main.m -o "$app/Contents/MacOS/ClashPanel"
mkdir -p "$app/Contents/Resources"
cp ../../shared/control.py firefox_prefs.py "$app/Contents/Resources/"
cp ../../assets/RelayHarbor.icns "$app/Contents/Resources/"
codesign --force -s - "$app"
