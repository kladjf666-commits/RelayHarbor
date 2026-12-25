//go:build darwin && !probe

package main

import (
	"net/netip"
	"testing"

	tun "github.com/metacubex/sing-tun"
)

// Check sing-tun's actual Darwin plans without opening a device.
func TestDarwinRoutes(t *testing.T) {
	for _, v6 := range []bool{false, true} {
		o := tun.Options{AutoRoute: true, DNSMode: tun.DNSModeNative}
		configure(&o, v6)
		routes, err := o.BuildAutoRouteRanges(false)
		if err != nil {
			t.Fatal(err)
		}
		for _, r := range routes {
			if r.Bits() == 0 || (!v6 && r.Addr().Is6()) {
				t.Fatalf("unexpected route %v", r)
			}
		}
		for _, address := range []string{"1.0.0.1", "65.0.0.1", "129.0.0.1", "193.0.0.1", "198.18.0.2", "2001:db8::1", "9000::1", "fdfe:dcba:9876::2"} {
			ip := netip.MustParseAddr(address)
			found := false
			for _, r := range routes {
				found = found || r.Contains(ip)
			}
			if found != (ip.Is4() || v6) {
				t.Errorf("unexpected routing of %s with IPv6=%v", address, v6)
			}
		}
		dns, err := o.DNSServerAddress()
		if err != nil || len(dns) < 1 || dns[0].String() != "198.18.0.2" ||
			(v6 && (len(dns) != 2 || dns[1].String() != "fdfe:dcba:9876::2")) || (!v6 && len(dns) != 1) {
			t.Fatalf("unexpected resolvers %v, %v", dns, err)
		}
	}
}
