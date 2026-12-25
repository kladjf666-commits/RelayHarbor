//go:build darwin

// Give the authenticated app's unprivileged Mihomo the utun opened by
// MetaCubeX sing-tun. No subscription, endpoint or file path is accepted.
package main

import (
	"os"
	"strconv"
	"strings"

	tun "github.com/metacubex/sing-tun"
	"golang.org/x/sys/unix"
)

func start() int {
	if os.Geteuid() != 0 || len(os.Args) != 3 {
		return 1
	}
	mtu, err := strconv.Atoi(os.Args[1])
	flags, err2 := strconv.Atoi(os.Args[2])
	if err != nil || err2 != nil || mtu < 1280 || mtu > 1500 || flags < 0 || flags > 3 {
		return 2
	}
	opts := tun.Options{MTU: uint32(mtu), AutoRoute: true, DNSMode: tun.DNSModeDisabled}
	if flags&1 != 0 {
		opts.DNSMode = tun.DNSModeNative
	}
	configure(&opts, flags&2 != 0)
	opts.Name = tun.CalculateInterfaceName("")
	dev, err := tun.New(opts)
	if err != nil {
		switch {
		case strings.Contains(err.Error(), "add route"):
			return 10
		case strings.Contains(err.Error(), "set DNS"):
			return 11
		default:
			return 12
		}
	}
	defer dev.Close()
	// sing-tun owns the descriptor. Only pass a duplicate of the control
	// socket whose kernel-assigned name matches this newly created interface.
	for fd := 3; fd < 256; fd++ {
		name, e := unix.GetsockoptString(fd, 2, 2) // SYSPROTO_CONTROL, UTUN_OPT_IFNAME
		if e != nil || name != opts.Name {
			continue
		}
		if unix.Sendmsg(0, []byte("DEVICE "+name+"\n"), unix.UnixRights(fd), nil, 0) != nil {
			return 13
		}
		var stop [1]byte
		if n, e := os.Stdin.Read(stop[:]); e == nil && n == 1 && stop[0] == 0 {
			return 0
		}
		return 7
	}
	return 13
}
func main() { os.Exit(start()) }
