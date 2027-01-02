// Package render turns typed VyosConfig and firewall ASTs into VyOS CLI `set` commands.
package render

import (
	"fmt"
	"strings"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
)

type builder struct {
	lines []string
}

func (b *builder) set(path, val string) {
	b.lines = append(b.lines, fmt.Sprintf("set %s '%s'", path, val))
}

func (b *builder) setInt(path string, val int) {
	b.lines = append(b.lines, fmt.Sprintf("set %s '%d'", path, val))
}

func (b *builder) raw(path string) {
	b.lines = append(b.lines, "set "+path)
}

func (b *builder) at(prefix string) scoped {
	return scoped{b: b, prefix: prefix}
}

type scoped struct {
	b      *builder
	prefix string
}

func (s scoped) set(path, val string)        { s.b.set(s.prefix+" "+path, val) }
func (s scoped) setInt(path string, val int) { s.b.setInt(s.prefix+" "+path, val) }
func (s scoped) raw(path string)             { s.b.raw(s.prefix + " " + path) }
func (s scoped) at(sub string) scoped        { return s.b.at(s.prefix + " " + sub) }
func (s scoped) ifSet(path, val string) {
	if val != "" {
		s.set(path, val)
	}
}

func hostRef(cfg *config.VyosConfig, key string) (string, error) {
	val, ok := cfg.System.Hosts.Get(key)
	if !ok {
		return "", fmt.Errorf("missing system.hosts.%s", key)
	}
	return val, nil
}

func renderSystem(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	dnsV4, err := hostRef(cfg, "dns_anycast_v4")
	if err != nil {
		return err
	}
	dnsV6, err := hostRef(cfg, "dns_anycast_v6")
	if err != nil {
		return err
	}

	sys := cfg.System
	sysS := b.at("system")
	sysS.set("host-name", host.HostName)
	sysS.set("domain-name", sys.DomainName)
	sysS.set("time-zone", sys.Timezone)
	sysS.set("name-server", dnsV4)
	sysS.set("name-server", dnsV6)
	sysS.setInt("option reboot-on-upgrade-failure", sys.UpgradeFailureRollbackMinutes)

	pkS := sysS.at(fmt.Sprintf("login user %s authentication public-keys %s", sys.SSH.AdminUser, sys.SSH.PublicKeyName))
	pkS.set("type", host.SSHKeyType)
	pkS.set("key", host.SSHKeyData)

	if dm := sys.SSH.DriftMonitor; dm != nil {
		ogS := sysS.at("login operator-group " + dm.OperatorGroup)
		for _, cmd := range dm.AllowCommands {
			ogS.set("command-policy allow", cmd)
		}
		dmUser := sysS.at("login user " + dm.User)
		dmUser.set("operator group", dm.OperatorGroup)
		dmKey := dmUser.at("authentication public-keys " + dm.PublicKeyName)
		dmKey.set("type", dm.PublicKeyType)
		dmKey.set("key", dm.PublicKeyData)
		dmKey.ifSet("options", dm.PublicKeyOptions)
	}

	ntpS := b.at("service ntp")
	for _, cidr := range sys.NTP.AllowedClientCIDRs {
		ntpS.set("allow-client address", cidr)
	}
	for _, server := range sys.NTP.Servers {
		ntpS.raw("server " + server)
	}

	listenAddrs, err := deriveSSHListenAddresses(cfg, host)
	if err != nil {
		return err
	}
	sshS := b.at("service ssh")
	sshS.setInt("port", sys.SSH.Port)
	for _, addr := range listenAddrs {
		sshS.set("listen-address", addr)
	}
	sshS.raw("disable-password-authentication")
	return nil
}

func deriveSSHListenAddresses(cfg *config.VyosConfig, host config.HostContext) ([]string, error) {
	vlansByIface := make(map[string]config.VLANConfig, len(cfg.Interfaces.VLANs))
	for _, vlan := range cfg.Interfaces.VLANs {
		vlansByIface[fmt.Sprintf("eth0.%d", vlan.ID)] = vlan
	}
	var addresses []string
	for _, iface := range cfg.System.SSH.ListenInterfaces {
		if vlan, ok := vlansByIface[iface]; ok {
			ips, err := vlan.HostIPs(host.NodeOffset)
			if err != nil {
				return nil, err
			}
			addresses = append(addresses, ips...)
			continue
		}
		if wgCfg, ok := cfg.WireGuard.Interfaces.Get(iface); ok {
			for _, cidr := range wgCfg.Addresses {
				addr, _, _ := strings.Cut(cidr, "/")
				addresses = append(addresses, addr)
			}
			continue
		}
		return nil, fmt.Errorf("unknown interface %q in system.ssh.listen_interfaces", iface)
	}
	return addresses, nil
}

func renderInterfaces(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	nat64 := cfg.System.NAT64
	ifaces := cfg.Interfaces
	onboardingPrefix, err := config.SplitIPv6Prefix(ifaces.Onboarding.IPv6CIDR, "onboarding")
	if err != nil {
		return err
	}

	dum := b.at("interfaces dummy " + nat64.DummyInterface)
	dum.set("description", "NAT64 Jool pool4 address.")
	dum.set("address", nat64.IPv4PoolAddress+"/32")

	eth0 := b.at("interfaces ethernet eth0")
	eth0.set("description", "LAN VLAN trunk interface.")
	eth0.set("address", fmt.Sprintf("%s::%s/64", onboardingPrefix, host.NodeOffset))

	for _, vlan := range ifaces.VLANs {
		ipv6Prefix, err := config.SplitIPv6Prefix(vlan.IPv6CIDR, fmt.Sprintf("VLAN %d", vlan.ID))
		if err != nil {
			return err
		}
		vif := eth0.at(fmt.Sprintf("vif %d", vlan.ID))
		vif.set("description", vlan.Description)
		if vlan.IPv4CIDR != "" {
			ipv4Prefix, ipv4Len, err := config.SplitIPv4Subnet(vlan.IPv4CIDR, fmt.Sprintf("VLAN %d", vlan.ID))
			if err != nil {
				return err
			}
			vif.set("address", fmt.Sprintf("%s.%s/%d", ipv4Prefix, host.NodeOffset, ipv4Len))
		}
		vif.set("address", fmt.Sprintf("%s::%s/64", ipv6Prefix, host.NodeOffset))
	}

	wan := ifaces.WAN
	wanS := b.at("interfaces ethernet " + wan.Interface)
	wanS.set("description", wan.Description)
	wanS.set("address", "dhcp")
	wanS.raw("ipv6 address autoconf")
	wanS.set("dhcpv6-options duid", wan.DHCPv6DUID)
	wanS.raw("dhcpv6-options no-release")
	wanS.setInt("dhcpv6-options pd 0 length", wan.DHCPv6PDPrefixLen)
	for _, vlan := range ifaces.VLANs {
		if vlan.IPv6PDSLAID != nil {
			pdIf := wanS.at(fmt.Sprintf("dhcpv6-options pd 0 interface eth0.%d", vlan.ID))
			pdIf.set("sla-id", *vlan.IPv6PDSLAID)
			pdIf.set("address", "1")
		}
	}
	if !cfg.System.CutoverActive {
		wanS.raw("disable")
	}
	return nil
}

func emitVRRPGroup(b *builder, name, desc string, vrid int, iface string, addrs []string, cutover bool) {
	g := b.at("high-availability vrrp group " + name)
	g.set("description", desc)
	g.setInt("vrid", vrid)
	g.raw("no-preempt")
	g.set("interface", iface)
	for _, addr := range addrs {
		g.set("address", addr)
	}
	if !cutover {
		g.raw("disable")
	}
}

func renderVRRP(b *builder, cfg *config.VyosConfig) error {
	cutover := cfg.System.CutoverActive
	ifaces := cfg.Interfaces
	for _, vlan := range ifaces.VLANs {
		ipv6Prefix, err := config.SplitIPv6Prefix(vlan.IPv6CIDR, fmt.Sprintf("VLAN %d", vlan.ID))
		if err != nil {
			return err
		}
		iface := fmt.Sprintf("eth0.%d", vlan.ID)
		if vlan.IPv4CIDR != "" {
			ipv4Prefix, ipv4Len, err := config.SplitIPv4Subnet(vlan.IPv4CIDR, fmt.Sprintf("VLAN %d", vlan.ID))
			if err != nil {
				return err
			}
			emitVRRPGroup(b, "v4-"+vlan.Name, vlan.Description, vlan.ID, iface, []string{fmt.Sprintf("%s.1/%d", ipv4Prefix, ipv4Len)}, cutover)
		}
		emitVRRPGroup(b, "v6-"+vlan.Name, vlan.Description, vlan.ID+100, iface, []string{ipv6Prefix + "::1/64", "fe80::1/64"}, cutover)
	}

	onboardingPrefix, err := config.SplitIPv6Prefix(ifaces.Onboarding.IPv6CIDR, "onboarding")
	if err != nil {
		return err
	}
	emitVRRPGroup(b, "v6-onboarding", ifaces.Onboarding.Description, ifaces.Onboarding.VRRPIPv6VRID, "eth0", []string{onboardingPrefix + "::1/64", "fe80::1/64"}, cutover)

	sg := b.at("high-availability vrrp sync-group " + ifaces.VRRPSyncGroup.Name)
	for _, vlan := range ifaces.VLANs {
		if vlan.IPv4CIDR != "" {
			sg.set("member", "v4-"+vlan.Name)
		}
		sg.set("member", "v6-"+vlan.Name)
	}
	sg.set("member", "v6-onboarding")
	for _, state := range []string{"master", "backup", "fault", "stop"} {
		sg.set("transition-script "+state, ifaces.VRRPSyncGroup.TransitionScript+" "+state)
	}
	return nil
}

// NonFirewall renders system, interfaces, VRRP, services, NAT, and routing in exact order.
func NonFirewall(cfg *config.VyosConfig, host config.HostContext) ([]string, error) {
	var b builder
	if err := renderSystem(&b, cfg, host); err != nil {
		return nil, err
	}
	if err := renderInterfaces(&b, cfg, host); err != nil {
		return nil, err
	}
	if err := renderVRRP(&b, cfg); err != nil {
		return nil, err
	}
	if err := renderServices(&b, cfg, host); err != nil {
		return nil, err
	}
	if err := renderNAT(&b, cfg, host); err != nil {
		return nil, err
	}
	if err := renderRouting(&b, cfg, host); err != nil {
		return nil, err
	}
	return b.lines, nil
}

// Section renders one named slice ('non-firewall', 'firewall', 'base', 'secrets', or 'all').
func Section(cfg *config.VyosConfig, host config.HostContext, section string) ([]string, error) {
	switch section {
	case "non-firewall":
		return NonFirewall(cfg, host)
	case "firewall":
		fw, err := firewall.Compile(cfg, host)
		if err != nil {
			return nil, err
		}
		return Firewall(fw), nil
	case "base":
		nonFW, err := NonFirewall(cfg, host)
		if err != nil {
			return nil, err
		}
		fw, err := firewall.Compile(cfg, host)
		if err != nil {
			return nil, err
		}
		return append(nonFW, Firewall(fw)...), nil
	case "secrets":
		return Secrets(cfg, host)
	case "all":
		base, err := Section(cfg, host, "base")
		if err != nil {
			return nil, err
		}
		sec, err := Secrets(cfg, host)
		if err != nil {
			return nil, err
		}
		return append(base, sec...), nil
	default:
		return nil, fmt.Errorf("unsupported render section %q", section)
	}
}
