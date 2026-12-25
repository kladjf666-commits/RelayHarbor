#!/bin/bash
set -euo pipefail
out="$1"
case "$out" in /*) ;; *) out="$PWD/$out";; esac
cd "$(dirname "$0")"
# Use the offline toolchain and module cache already used for Mihomo.
cache="$HOME/Developer/RelayHarbor-Android"
if [[ -z "${GO:-}" && -x "$cache/go/bin/go" ]]; then
    GO="$cache/go/bin/go"
    export GOPATH="${GOPATH:-$cache/gopath}" GOCACHE="${GOCACHE:-$cache/gocache}"
fi
export GOWORK=off GOPROXY=off GOTOOLCHAIN=local GOFLAGS=''
case "${2:-}" in
    probe) flags=-tags=probe ;;
    '') flags=-tags=production ;;
    *) exit 2 ;;
esac
"${GO:-go}" build -mod=readonly -buildvcs=false -trimpath "$flags" -o "$out" .
lib=$("${GO:-go}" list -mod=readonly -m -f '{{.Dir}}' github.com/metacubex/sing-tun)
cp "$lib/LICENSE" "$out-LICENSE"
