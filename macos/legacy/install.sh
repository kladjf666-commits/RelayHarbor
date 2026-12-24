#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
support="$HOME/Library/Application Support"
verge="$support/io.github.clash-verge-rev.clash-verge-rev/profiles/Script.js"
runtime="$support/Firefox Oregon Relay/browser-switch"
label=local.oregon.browser-switch
domain="gui/$(id -u)"
agent="$HOME/Library/LaunchAgents/$label.plist"
app="住宅 IP 助手.app"
if [[ ! -f "$verge" ]]; then
  echo "请先启动 Clash Verge Rev，并确认已创建全局脚本。"; exit 1
fi
if [[ -e "$HOME/Applications/$app" && ! -L "$HOME/Applications/$app" ]]; then
  echo "应用目录已有同名实体文件，请先备份并移开。"; exit 1
fi
if ! cmp -s Script.js "$verge" && [[ "${1:-}" != --replace-script ]]; then
  echo "全局脚本与项目不同。先检查差异，确认替换后运行 ./install.sh --replace-script"; exit 1
fi
/usr/bin/python3 -c 'import sys;sys.exit(sys.version_info<(3,9))' || { echo "需要系统 Python 3.9+"; exit 1; }
./build.sh
mkdir -p "$runtime" "$HOME/Library/LaunchAgents" "$HOME/Applications"
backup=$(mktemp -d "$runtime/backup.XXXXXX")
echo "备份位置 $backup"
cp "$verge" "$backup/Script.js"
if [[ -f "$agent" ]]; then cp "$agent" "$backup/"; fi
for f in control.py browser_proxy.py firefox_prefs.py switch.py; do
  if [[ -f "$runtime/$f" ]]; then cp "$runtime/$f" "$backup/"; fi
done
if [[ ! -f "$runtime/browser-mode" ]]; then printf off > "$runtime/browser-mode"; fi
/usr/bin/python3 - "$agent.new" "$label" "$runtime/switch.py" <<'PY'
import plistlib,sys
path,label,script=sys.argv[1:]
with open(path,'wb') as output:
    plistlib.dump(dict(Label=label,ProgramArguments=['/usr/bin/python3','-I',script],
                       RunAtLoad=True,KeepAlive=True,ThrottleInterval=10),output)
PY
plutil -lint "$agent.new"
install -m 600 ../../shared/control.py "$runtime/control.py"
install -m 600 ../../shared/browser_proxy.py "$runtime/browser_proxy.py"
install -m 600 firefox_prefs.py "$runtime/firefox_prefs.py"
install -m 600 gateway.py "$runtime/switch.py"
install -m 600 Script.js "$verge"
launchctl bootout "$domain/$label" 2>/dev/null || true
mv "$agent.new" "$agent"
launchctl bootstrap "$domain" "$agent"
ln -sfn "$(cd ../../build && pwd)/$app" "$HOME/Applications/$app"
echo "安装完成。请在 Clash Verge 中重新加载配置，保持规则模式。"
