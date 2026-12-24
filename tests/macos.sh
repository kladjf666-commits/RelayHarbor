#!/bin/bash
# Stage only test copies. Never install, start the gateway or launch a browser.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
lab=$(mktemp -d)
trap 'rm -rf "$lab"' EXIT
export HOME="$lab/home" CFFIXED_USER_HOME="$lab/home" TMPDIR="$lab/tmp"
mkdir -p "$HOME" "$TMPDIR" "$lab/staged"
cp shared/control.py shared/browser_proxy.py macos/legacy/firefox_prefs.py "$lab/staged/"
cp macos/legacy/gateway.py "$lab/staged/switch.py"
clang -fobjc-arc -fblocks -framework Cocoa tests/macos_ui.m -o "$lab/panel-test"
/usr/bin/python3 -I -B - "$lab" <<'PY'
from pathlib import Path
import runpy, subprocess, sys
lab = Path(sys.argv[1])
folder = lab/'staged'
gateway = runpy.run_path(str(folder/'switch.py'))
assert gateway['MODE'].parent == folder
assert gateway['controller']['RUNTIME'].is_relative_to(lab)
def check(status):
    subprocess.run([lab/'panel-test',folder,status],check=True,timeout=15)
for status in ('conflict','ready'):
    with gateway['listener_state'](status.encode()):
        check(status)
check('offline')  # old "ready" text, no lock
print('AppKit and staged service checks passed')
PY
