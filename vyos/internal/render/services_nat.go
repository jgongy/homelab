package render

import (
	"fmt"
	"slices"

	"github.com/jackie/homelab/vyos/internal/config"
)

func emitRA(b *builder, iface, dnsV6, raPrefix string, cutover bool) {
	ra := b.at("service router-advert interface " + iface)
	ra.set("name-server", dnsV6)
	ra.raw("prefix " + raPrefix)
	if !cutover {
		ra.raw("no-send-advert")
	}
}

func renderServices(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	dnsV4, err := hostRef(cfg, "dns_anycast_v4")
	if err != nil {
		return err
	}
	dnsV6, err := hostRef(cfg, "dns_anycast_v6")
	if err != nil {
		return err
	}

	cutover := cfg.System.CutoverActive
	dhcp := b.at("service dhcp-server")
	if !cutover {
		dhcp.raw("disable")
	}
	ha := dhcp.at("high-availability")
	ha.set("mode", "active-passive")
	ha.set("name", host.HAPeerName)
	ha.set("source-address", host.ManagementV4)
	ha.set("remote", host.HAPeerV4)
	ha.set("status", host.KeaHARole)

	for _, subnet := range cfg.Services.DHCPSubnets {
		netS := dhcp.at("shared-network-name " + subnet.Name)
		netS.raw("authoritative")
		subS := netS.at("subnet " + subnet.CIDR)
		subS.setInt("subnet-id", subnet.SubnetID)
		subS.set("option default-router", subnet.Gateway)
		subS.set("option name-server", dnsV4)
		subS.set("option ntp-server", subnet.Gateway)
		subS.setInt("lease", subnet.Lease)
		for idx, pool := range subnet.Ranges {
			r := subS.at(fmt.Sprintf("range %d", idx))
			r.set("start", pool.Start)
			r.set("stop", pool.Stop)
		}
		for _, mapping := range subnet.StaticMappings {
			m := subS.at("static-mapping " + mapping.Name)
			m.set("ip-address", mapping.IP)
			m.set("mac", mapping.MAC)
		}
	}

	for _, vlan := range cfg.Interfaces.VLANs {
		if !vlan.RouterAdvertisements {
			continue
		}
		ipv6Prefix, err := config.SplitIPv6Prefix(vlan.IPv6CIDR, fmt.Sprintf("VLAN %d", vlan.ID))
		if err != nil {
			return err
		}
		raPrefix := ipv6Prefix + "::/64"
		if vlan.IPv6PDSLAID != nil {
			raPrefix = "::/64"
		}
		emitRA(b, fmt.Sprintf("eth0.%d", vlan.ID), dnsV6, raPrefix, cutover)
	}
	onboardingPrefix, err := config.SplitIPv6Prefix(cfg.Interfaces.Onboarding.IPv6CIDR, "onboarding")
	if err != nil {
		return err
	}
	emitRA(b, "eth0", dnsV6, onboardingPrefix+"::/64", cutover)

	mdns := cfg.Services.MDNSRepeater
	mdnsS := b.at("service mdns repeater")
	for _, iface := range mdns.Interfaces {
		mdnsS.set("interface", iface)
	}
	mdnsS.set("ip-version", mdns.IPVersion)
	if mdns.VRRPDisable {
		mdnsS.raw("vrrp-disable")
	}
	if !cutover {
		mdnsS.raw("disable")
	}
	return renderConntrackSync(b, cfg, host)
}

func nodeInterfaceIPs(cfg *config.VyosConfig, offset string) ([]string, error) {
	onboardingV6, err := config.SplitIPv6Prefix(cfg.Interfaces.Onboarding.IPv6CIDR, "onboarding")
	if err != nil {
		return nil, err
	}
	ips := []string{onboardingV6 + "::" + offset}
	for _, vlan := range cfg.Interfaces.VLANs {
		vlanIPs, err := vlan.HostIPs(offset)
		if err != nil {
			return nil, err
		}
		ips = append(ips, vlanIPs...)
	}
	return ips, nil
}

func renderConntrackSync(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	ct := cfg.Services.ConntrackSync
	cs := b.at("service conntrack-sync")
	for _, proto := range ct.AcceptProtocols {
		cs.set("accept-protocol", proto)
	}
	cs.set("failover-mechanism vrrp sync-group", cfg.Interfaces.VRRPSyncGroup.Name)
	csIf := cs.at("interface " + ct.Interface)
	csIf.set("peer", host.HAPeerV4)
	csIf.setInt("port", ct.Port)
	cs.set("listen-address", host.ManagementV4)

	ignoreAddrs := slices.Clone(ct.StaticIgnoreAddresses)
	for _, offset := range []string{host.NodeOffset, host.HAPeerOffset} {
		ips, err := nodeInterfaceIPs(cfg, offset)
		if err != nil {
			return err
		}
		ignoreAddrs = append(ignoreAddrs, ips...)
	}
	for _, addr := range ignoreAddrs {
		cs.set("ignore-address", addr)
	}
	if ct.StartupResync {
		cs.raw("startup-resync")
	}
	return nil
}

func renderNAT(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	nat := cfg.NAT
	for _, rule := range nat.NAT64Source {
		srcPrefix, err := config.ResolveReference(rule.SourcePrefix, cfg, host)
		if err != nil {
			return err
		}
		transAddr, err := config.ResolveReference(rule.TranslationAddress, cfg, host)
		if err != nil {
			return err
		}
		transPort, err := config.ResolveReference(rule.TranslationPort, cfg, host)
		if err != nil {
			return err
		}
		r := b.at(fmt.Sprintf("nat64 source rule %d", rule.Rule))
		r.set("description", rule.Description)
		r.set("source prefix", srcPrefix)
		pool := r.at(fmt.Sprintf("translation pool %d", rule.PoolID))
		pool.set("address", transAddr)
		pool.set("port", transPort)
	}

	for _, rule := range nat.NAT44Source {
		srcAddr, err := config.ResolveReference(rule.SourceAddress, cfg, host)
		if err != nil {
			return err
		}
		var dstAddr string
		if rule.DestinationAddress != "" {
			dstAddr, err = config.ResolveReference(rule.DestinationAddress, cfg, host)
			if err != nil {
				return err
			}
		}
		r := b.at(fmt.Sprintf("nat source rule %d", rule.Rule))
		r.set("description", rule.Description)
		r.set("outbound-interface name", rule.OutboundInterface)
		r.ifSet("protocol", rule.Protocol)
		r.set("source address", srcAddr)
		r.ifSet("destination address", dstAddr)
		r.set("translation address", rule.TranslationAddress)
		r.ifSet("translation port", rule.TranslationPort)
	}

	for _, rule := range nat.NAT66Source {
		srcPrefix, err := config.ResolveReference(rule.SourcePrefix, cfg, host)
		if err != nil {
			return err
		}
		dstPrefix, err := config.ResolveReference(rule.DestinationPrefix, cfg, host)
		if err != nil {
			return err
		}
		r := b.at(fmt.Sprintf("nat66 source rule %d", rule.Rule))
		r.set("description", rule.Description)
		r.set("outbound-interface name", rule.OutboundInterface)
		r.set("source prefix", srcPrefix)
		r.set("destination prefix", dstPrefix)
		r.set("translation address", rule.TranslationAddress)
	}

	dnsRedirect := nat.DNSRedirect
	if dnsRedirect.Selector != "router_advertisements_vlans" {
		return fmt.Errorf("unsupported nat.dns_redirect selector %q", dnsRedirect.Selector)
	}
	transIP, err := config.ResolveReference(dnsRedirect.TranslationAddress, cfg, host)
	if err != nil {
		return err
	}
	idx := 0
	for _, vlan := range cfg.Interfaces.VLANs {
		if !vlan.RouterAdvertisements || vlan.IPv4CIDR == "" {
			continue
		}
		ruleID := dnsRedirect.BaseRule + idx*dnsRedirect.Step
		idx++
		r := b.at(fmt.Sprintf("nat destination rule %d", ruleID))
		r.set("description", fmt.Sprintf("Redirect hardcoded 8.8.8.8 DNS queries on VLAN %d to internal DNS.", vlan.ID))
		r.set("inbound-interface name", fmt.Sprintf("eth0.%d", vlan.ID))
		r.set("protocol", dnsRedirect.Protocol)
		r.set("destination address", dnsRedirect.DestinationAddress)
		r.setInt("destination port", dnsRedirect.DestinationPort)
		r.set("translation address", transIP)
		r.setInt("translation port", dnsRedirect.TranslationPort)
	}
	return nil
}
