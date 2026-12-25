//go:build darwin && !probe

package main

import (
	tun "github.com/metacubex/sing-tun"
	"net/netip"
)

func configure(o *tun.Options, ipv6 bool) {
	o.Inet4Address = []netip.Prefix{netip.MustParsePrefix("198.18.0.1/30")}
	if ipv6 {
		o.Inet6Address = []netip.Prefix{netip.MustParsePrefix("fdfe:dcba:9876::1/126")}
	}
}
