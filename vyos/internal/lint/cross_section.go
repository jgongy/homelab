package lint

import (
	"fmt"
	"net/netip"
	"slices"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
)

func checkMDNSConsistency(cfg *config.VyosConfig, hostName string, fw *firewall.Config, sim *firewall.Simulator, errs *[]string) {
	mdns := cfg.Services.MDNSRepeater
	mdnsGroup, _ := fw.InterfaceGroups.Get("mdns-if")
	if !slices.Equal(mdnsGroup.Members, mdns.Interfaces) {
		*errs = append(*errs, fmt.Sprintf(
			"[%s] mdns-if (%v) != services.mdns_repeater.interfaces (%v)",
			hostName, mdnsGroup.Members, mdns.Interfaces,
		))
	}
	for _, iface := range mdns.Interfaces {
		d4, err4 := sim.Evaluate(firewall.Packet{Family: "ipv4", Chain: "input", InboundInterface: iface, Protocol: "udp", DestinationPort: 5353})
		d6, err6 := sim.Evaluate(firewall.Packet{Family: "ipv6", Chain: "input", InboundInterface: iface, Protocol: "udp", DestinationPort: 5353})
		if err4 != nil || err6 != nil {
			*errs = append(*errs, fmt.Sprintf("[%s] mDNS simulation error on %s: %v %v", hostName, iface, err4, err6))
			continue
		}
		switch mdns.IPVersion {
		case "ipv4":
			if d4.Action != "accept" || d6.Action != "drop" {
				*errs = append(*errs, fmt.Sprintf("[%s] mDNS IPv4 mismatch on %s (v4=%s, v6=%s)", hostName, iface, d4.Action, d6.Action))
			}
		case "ipv6":
			if d6.Action != "accept" || d4.Action != "drop" {
				*errs = append(*errs, fmt.Sprintf("[%s] mDNS IPv6 mismatch on %s (v4=%s, v6=%s)", hostName, iface, d4.Action, d6.Action))
			}
		case "both":
			if d4.Action != "accept" || d6.Action != "accept" {
				*errs = append(*errs, fmt.Sprintf("[%s] mDNS dual-stack mismatch on %s", hostName, iface))
			}
		}
	}
}

func checkDHCPConsistency(
	cfg *config.VyosConfig,
	hostName string,
	fw *firewall.Config,
	vlanByID map[int]config.VLANConfig,
	errs *[]string,
) {
	dhcpGroup, _ := fw.InterfaceGroups.Get("dhcp-if")
	for _, subnet := range cfg.Services.DHCPSubnets {
		vlan, ok := vlanByID[subnet.SubnetID]
		if !ok {
			*errs = append(*errs, fmt.Sprintf("[%s] DHCP subnet %q references missing VLAN %d", hostName, subnet.Name, subnet.SubnetID))
			continue
		}
		if vlan.IPv4CIDR != subnet.CIDR {
			*errs = append(*errs, fmt.Sprintf("[%s] DHCP subnet %q CIDR != VLAN %d ipv4_cidr", hostName, subnet.Name, subnet.SubnetID))
		}
		vlanIf := fmt.Sprintf("eth0.%d", subnet.SubnetID)
		if !slices.Contains(dhcpGroup.Members, vlanIf) {
			*errs = append(*errs, fmt.Sprintf("[%s] DHCP VLAN %s missing from dhcp-if", hostName, vlanIf))
		}

		netPrefix, err := netip.ParsePrefix(subnet.CIDR)
		if err != nil || !netPrefix.Addr().Is4() || netPrefix != netPrefix.Masked() {
			*errs = append(*errs, fmt.Sprintf("[%s] DHCP subnet %q invalid IPv4 CIDR %q", hostName, subnet.Name, subnet.CIDR))
			continue
		}
		if gw, err := netip.ParseAddr(subnet.Gateway); err != nil || !netPrefix.Contains(gw) {
			*errs = append(*errs, fmt.Sprintf("[%s] DHCP gateway %s outside %s", hostName, subnet.Gateway, subnet.CIDR))
		}
		for _, pool := range subnet.Ranges {
			startAddr, errS := netip.ParseAddr(pool.Start)
			stopAddr, errE := netip.ParseAddr(pool.Stop)
			if errS != nil || errE != nil || !netPrefix.Contains(startAddr) || !netPrefix.Contains(stopAddr) {
				*errs = append(*errs, fmt.Sprintf("[%s] DHCP range %s-%s outside %s", hostName, pool.Start, pool.Stop, subnet.CIDR))
			}
		}
		for _, mapping := range subnet.StaticMappings {
			if ip, err := netip.ParseAddr(mapping.IP); err != nil || !netPrefix.Contains(ip) {
				*errs = append(*errs, fmt.Sprintf("[%s] DHCP static mapping %s IP outside %s", hostName, mapping.Name, subnet.CIDR))
			}
		}
	}
}

func checkWireGuardAndRoutingAccess(cfg *config.VyosConfig, hostName string, sim *firewall.Simulator, errs *[]string) {
	wanIface := cfg.Interfaces.WAN.Interface
	for _, wgName := range cfg.WireGuard.Interfaces.Keys {
		wgPort := cfg.WireGuard.Interfaces.Values[wgName].Port
		for _, fam := range []string{"ipv4", "ipv6"} {
			dec, err := sim.Evaluate(firewall.Packet{
				Family:           fam,
				Chain:            "input",
				InboundInterface: wanIface,
				Protocol:         "udp",
				DestinationPort:  wgPort,
			})
			if err != nil || dec.Action != "accept" {
				*errs = append(*errs, fmt.Sprintf("[%s] WireGuard %s port %d blocked on %s (%s)", hostName, wgName, wgPort, wanIface, fam))
			}
		}
	}

	for _, group := range cfg.Routing.BGP.PeerGroups {
		fam := "ipv6"
		if group.AddressFamily == "ipv4-unicast" {
			fam = "ipv4"
		}
		for _, peer := range group.Peers {
			bgpDec, err := sim.Evaluate(firewall.Packet{
				Family:           fam,
				Chain:            "input",
				InboundInterface: group.Interface,
				Protocol:         "tcp",
				SourceIP:         peer.Address,
				DestinationPort:  179,
			})
			if err != nil || bgpDec.Action != "accept" {
				*errs = append(*errs, fmt.Sprintf("[%s] BGP peer %s on %s (%s) blocked on TCP 179", hostName, peer.Address, group.Interface, fam))
			}
			if group.BFDProfile != "" {
				for _, bfdPort := range []int{3784, 3785, 4784} {
					bfdDec, err := sim.Evaluate(firewall.Packet{
						Family:           fam,
						Chain:            "input",
						InboundInterface: group.Interface,
						Protocol:         "udp",
						SourceIP:         peer.Address,
						DestinationPort:  bfdPort,
					})
					if err != nil || bfdDec.Action != "accept" {
						*errs = append(*errs, fmt.Sprintf("[%s] BFD peer %s on %s (%s) blocked on UDP %d", hostName, peer.Address, group.Interface, fam, bfdPort))
					}
				}
			}
		}
	}
}

func checkNAT64Guards(cfg *config.VyosConfig, hostName string, sim *firewall.Simulator, errs *[]string) {
	wanIface := cfg.Interfaces.WAN.Interface
	checks := []struct {
		label    string
		pkt      firewall.Packet
		expected string
	}{
		{
			label:    "ipv6 prerouting RFC1918 NAT64 embedding drop",
			pkt:      firewall.Packet{Family: "ipv6", Chain: "prerouting", InboundInterface: "eth0.2", Protocol: "tcp", DestinationIP: "64:ff9b::a00:1", DestinationPort: 443},
			expected: "drop",
		},
		{
			label:    "ipv6 prerouting client port 53 NAT64 drop",
			pkt:      firewall.Packet{Family: "ipv6", Chain: "prerouting", InboundInterface: "eth0.2", Protocol: "udp", DestinationIP: "64:ff9b::101:101", DestinationPort: 53},
			expected: "drop",
		},
		{
			label:    "ipv6 prerouting global HTTPS NAT64 accept",
			pkt:      firewall.Packet{Family: "ipv6", Chain: "prerouting", InboundInterface: "eth0.2", Protocol: "tcp", DestinationIP: "64:ff9b::101:101", DestinationPort: 443},
			expected: "accept",
		},
		{
			label:    "ipv6 forward untranslated NAT64 WAN drop",
			pkt:      firewall.Packet{Family: "ipv6", Chain: "forward", InboundInterface: "eth0.2", OutboundInterface: wanIface, Protocol: "tcp", SourceIP: "fd0d:5283:9200:2000::100", DestinationIP: "64:ff9b::101:101", DestinationPort: 443},
			expected: "drop",
		},
	}
	for _, check := range checks {
		dec, err := sim.Evaluate(check.pkt)
		if err != nil || dec.Action != check.expected {
			*errs = append(*errs, fmt.Sprintf("[%s] NAT64 guard failed (%s: expected %s)", hostName, check.label, check.expected))
		}
	}
}

func checkConntrackSyncAccess(cfg *config.VyosConfig, host config.HostContext, sim *firewall.Simulator, validIfs map[string]struct{}, errs *[]string) {
	ct := cfg.Services.ConntrackSync
	if _, ok := validIfs[ct.Interface]; !ok {
		*errs = append(*errs, fmt.Sprintf("[%s] conntrack_sync unknown interface %q", host.HostName, ct.Interface))
	}
	if ct.Port < 1 || ct.Port > 65535 {
		*errs = append(*errs, fmt.Sprintf("[%s] conntrack_sync invalid port %d", host.HostName, ct.Port))
	}
	for _, addr := range ct.StaticIgnoreAddresses {
		if _, err := config.ParseAddrOrPrefix(addr); err != nil {
			*errs = append(*errs, fmt.Sprintf("[%s] conntrack_sync invalid ignore-address %q: %v", host.HostName, addr, err))
		}
	}

	peerDec, err := sim.Evaluate(firewall.Packet{
		Family:           "ipv4",
		Chain:            "input",
		InboundInterface: ct.Interface,
		Protocol:         "udp",
		SourceIP:         host.HAPeerV4,
		DestinationIP:    host.ManagementV4,
		DestinationPort:  ct.Port,
	})
	if err != nil || peerDec.Action != "accept" {
		*errs = append(*errs, fmt.Sprintf("[%s] conntrack-sync UDP %d from peer %s blocked on %s", host.HostName, ct.Port, host.HAPeerV4, ct.Interface))
	}
	lanDec, err := sim.Evaluate(firewall.Packet{
		Family:           "ipv4",
		Chain:            "input",
		InboundInterface: "eth0.2",
		Protocol:         "udp",
		SourceIP:         "10.0.2.50",
		DestinationIP:    host.ManagementV4,
		DestinationPort:  ct.Port,
	})
	if err != nil || lanDec.Action != "drop" {
		*errs = append(*errs, fmt.Sprintf("[%s] conntrack-sync UDP %d not blocked from Primary LAN", host.HostName, ct.Port))
	}
}

func checkSSHAccess(cfg *config.VyosConfig, host config.HostContext, sim *firewall.Simulator, errs *[]string) {
	sshPort := cfg.System.SSH.Port
	for _, iface := range cfg.System.SSH.ListenInterfaces {
		for _, famCheck := range []struct{ fam, ip string }{{"ipv4", host.ManagementV4}, {"ipv6", host.ManagementV6}} {
			dstIP := ""
			if iface == "eth0.99" {
				dstIP = famCheck.ip
			}
			dec, err := sim.Evaluate(firewall.Packet{
				Family:           famCheck.fam,
				Chain:            "input",
				InboundInterface: iface,
				Protocol:         "tcp",
				DestinationIP:    dstIP,
				DestinationPort:  sshPort,
			})
			if err != nil || dec.Action != "accept" {
				*errs = append(*errs, fmt.Sprintf("[%s] SSH listener %s (%s) not accepted on port %d", host.HostName, iface, famCheck.fam, sshPort))
			}
		}
	}
	for _, peerCheck := range []struct{ fam, ip string }{{"ipv4", host.HAPeerV4}, {"ipv6", host.HAPeerV6}} {
		dec, err := sim.Evaluate(firewall.Packet{
			Family:            peerCheck.fam,
			Chain:             "forward",
			InboundInterface:  "eth0.2",
			OutboundInterface: "eth0.99",
			Protocol:          "tcp",
			DestinationIP:     peerCheck.ip,
			DestinationPort:   sshPort,
		})
		if err != nil || dec.Action != "accept" {
			*errs = append(*errs, fmt.Sprintf("[%s] Primary LAN SSH to standby HA peer %s (%s) not accepted on port %d", host.HostName, peerCheck.ip, peerCheck.fam, sshPort))
		}
	}
}
