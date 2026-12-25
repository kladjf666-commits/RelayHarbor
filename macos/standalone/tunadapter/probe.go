//go:build darwin && probe

package main

import (
	"fmt"
	tun "github.com/metacubex/sing-tun"
	"net/netip"
	"os"
)

// No DNS registration or fallback routes in a live isolated probe.
func configure(o *tun.Options, _ bool) {
	o.DNSMode = tun.DNSModeDisabled
	o.Inet4Address = []netip.Prefix{netip.MustParsePrefix("192.0.2.1/30")}
	o.Inet4RouteAddress = []netip.Prefix{netip.MustParsePrefix("192.0.2.0/28")}
}

// Abort before opening any device if upstream route generation changes.
func init() {
	var o tun.Options
	o.AutoRoute = true
	configure(&o, true)
	ranges, err := o.BuildAutoRouteRanges(false)
	prefix := netip.MustParsePrefix("192.0.2.0/28")
	if err != nil || len(ranges) == 0 || o.DNSMode != tun.DNSModeDisabled || len(o.Inet6Address) != 0 {
		panic("unsafe probe configuration")
	}
	for _, r := range ranges {
		if !prefix.Contains(r.Addr()) || r.Bits() < prefix.Bits() {
			panic("unsafe probe route")
		}
	}
	if len(os.Args) == 2 && os.Args[1] == "--check" {
		fmt.Print(prefix)
		os.Exit(0)
	}
}
