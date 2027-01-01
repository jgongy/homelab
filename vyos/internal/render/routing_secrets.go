package render

import (
	"fmt"

	"github.com/jackie/homelab/vyos/internal/config"
)

func renderRouting(b *builder, cfg *config.VyosConfig, host config.HostContext) error {
	routing := cfg.Routing
	bfd := routing.BFD
	cutover := cfg.System.CutoverActive

	prof := b.at("protocols bfd profile " + bfd.Profile)
	prof.setInt("interval transmit", bfd.IntervalMS)
	prof.setInt("interval receive", bfd.IntervalMS)
	prof.setInt("interval multiplier", bfd.Multiplier)

	prefixSections := []struct {
		kind  string
		lists config.OrderedMap[config.PrefixListConfig]
	}{
		{kind: "prefix-list", lists: routing.PrefixLists},
		{kind: "prefix-list6", lists: routing.PrefixLists6},
	}
	for _, sec := range prefixSections {
		for _, listName := range sec.lists.Keys {
			plist := sec.lists.Values[listName]
			pl := b.at(fmt.Sprintf("policy %s %s", sec.kind, listName))
			pl.set("description", plist.Description)
			for _, entry := range plist.Rules {
				resolved, err := config.ResolveReference(entry.Prefix, cfg, host)
				if err != nil {
					return err
				}
				r := pl.at(fmt.Sprintf("rule %d", entry.Rule))
				r.set("action", entry.Action)
				r.set("prefix", resolved)
				if entry.LE != nil {
					r.setInt("le", *entry.LE)
				}
			}
		}
	}

	bgpCfg := routing.BGP
	bgpS := b.at("protocols bgp")
	bgpS.setInt("system-as", bgpCfg.LocalAS)
	bgpS.set("parameters router-id", host.RouterID)
	bgpS.setInt("address-family ipv4-unicast maximum-paths ebgp", bgpCfg.MaximumPaths)
	bgpS.setInt("address-family ipv6-unicast maximum-paths ebgp", bgpCfg.MaximumPaths)

	for _, route := range routing.StaticRoutes.IPv4 {
		nextHop, err := config.ResolveReference(route.NextHop, cfg, host)
		if err != nil {
			return err
		}
		b.setInt(fmt.Sprintf("protocols static route %s next-hop %s distance", route.Prefix, nextHop), route.Distance)
	}
	for _, route := range routing.StaticRoutes.IPv6 {
		nextHop, err := config.ResolveReference(route.NextHop, cfg, host)
		if err != nil {
			return err
		}
		b.setInt(fmt.Sprintf("protocols static route6 %s next-hop %s distance", route.Prefix, nextHop), route.Distance)
	}

	for _, group := range bgpCfg.PeerGroups {
		for _, peer := range group.Peers {
			if group.BFDProfile != "" {
				bfdPeer := b.at("protocols bfd peer " + peer.Address)
				bfdPeer.set("profile", group.BFDProfile)
				bfdPeer.set("source address", group.UpdateSource)
				bfdPeer.set("source interface", group.Interface)
				if !cutover {
					bfdPeer.raw("shutdown")
				}
			}
			nbr := bgpS.at("neighbor " + peer.Address)
			nbr.set("description", peer.Description)
			nbr.setInt("remote-as", group.RemoteAS)
			nbr.set("update-source", group.UpdateSource)
			nbr.setInt("timers keepalive", group.Keepalive)
			nbr.setInt("timers holdtime", group.Holdtime)
			if group.BFDProfile != "" {
				nbr.set("bfd profile", group.BFDProfile)
				nbr.raw("bfd strict")
			}
			af := nbr.at("address-family " + group.AddressFamily)
			af.set("prefix-list import", group.ImportPrefixList)
			af.set("prefix-list export", group.ExportPrefixList)
			if !cutover {
				nbr.raw("shutdown")
			}
		}
	}
	return nil
}

// Secrets renders WireGuard interface/peer keys and Porkbun DDNS credentials.
func Secrets(cfg *config.VyosConfig, host config.HostContext) ([]string, error) {
	if host.Secrets == nil {
		return nil, fmt.Errorf("missing secrets context")
	}
	cutover := cfg.System.CutoverActive
	var b builder

	for _, wgName := range cfg.WireGuard.Interfaces.Keys {
		wgCfg := cfg.WireGuard.Interfaces.Values[wgName]
		wgSecret, ok := host.Secrets.WireGuard[wgCfg.SecretSection]
		if !ok {
			return nil, fmt.Errorf("missing secret section %q for %s", wgCfg.SecretSection, wgName)
		}

		wgS := b.at("interfaces wireguard " + wgName)
		wgS.set("description", wgCfg.Description)
		wgS.setInt("port", wgCfg.Port)
		wgS.setInt("mtu", wgCfg.MTU)
		for _, addr := range wgCfg.Addresses {
			wgS.set("address", addr)
		}
		if !cutover {
			wgS.raw("disable")
		}

		for _, peer := range wgCfg.Peers {
			p := wgS.at("peer " + peer.Name)
			p.set("description", peer.Description)
			for _, allowedIP := range peer.AllowedIPs {
				p.set("allowed-ips", allowedIP)
			}
			if peer.Port != nil {
				p.setInt("port", *peer.Port)
			}
			if peer.PersistentKeepalive != nil {
				p.setInt("persistent-keepalive", *peer.PersistentKeepalive)
			}
		}

		wgS.set("private-key", wgSecret.ServerPrivateKey)
		for _, peer := range wgCfg.Peers {
			peerSecret, ok := wgSecret.Peers[peer.SecretKey]
			if !ok {
				return nil, fmt.Errorf("missing secret peer %q under %q", peer.SecretKey, wgCfg.SecretSection)
			}
			p := wgS.at("peer " + peer.Name)
			p.set("public-key", peerSecret.PublicKey)
			p.set("preshared-key", peerSecret.PSK)
			if peer.HasEndpoint {
				p.set("address", peerSecret.Endpoint)
			}
		}
	}

	if cutover {
		if host.Secrets.Porkbun == nil {
			return nil, fmt.Errorf("missing secret section 'vyos_ddclient_porkbun'")
		}
		ddns := cfg.System.DynamicDNS
		porkbun := host.Secrets.Porkbun
		dyn := b.at("service dns dynamic name " + ddns.ProviderName)
		dyn.set("description", ddns.Description)
		dyn.raw("address web")
		dyn.set("ip-version", "both")
		dyn.set("protocol", ddns.ProviderName)
		dyn.set("zone", ddns.Zone)
		dyn.set("host-name", ddns.Hostname)
		dyn.set("username", porkbun.APIKey)
		dyn.set("password", porkbun.SecretAPIKey)
	}
	return b.lines, nil
}
