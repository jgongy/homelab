package render

import (
	"fmt"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
)

// Firewall renders global state policy, groups, and all IPv4/IPv6 filter chains.
func Firewall(fw *firewall.Config) []string {
	var b builder
	state := b.at("firewall global-options state-policy")
	state.set("established action", fw.StatePolicy.Established)
	state.set("related action", fw.StatePolicy.Related)
	state.set("invalid action", fw.StatePolicy.Invalid)

	groupSections := []struct {
		kind        string
		leafKeyword string
		groups      config.OrderedMap[firewall.GroupEntry]
	}{
		{kind: "network-group", leafKeyword: "network", groups: fw.NetworkGroups},
		{kind: "ipv6-network-group", leafKeyword: "network", groups: fw.IPv6NetworkGroups},
		{kind: "address-group", leafKeyword: "address", groups: fw.AddressGroups},
		{kind: "ipv6-address-group", leafKeyword: "address", groups: fw.IPv6AddressGroups},
		{kind: "interface-group", leafKeyword: "interface", groups: fw.InterfaceGroups},
	}
	for _, sec := range groupSections {
		for _, name := range sec.groups.Keys {
			entry := sec.groups.Values[name]
			g := b.at(fmt.Sprintf("firewall group %s %s", sec.kind, name))
			g.set("description", entry.Description)
			for _, member := range entry.Members {
				g.set(sec.leafKeyword, member)
			}
		}
	}

	chainOrder := []firewall.ChainKey{
		{Family: "ipv4", Hook: "input", Table: "filter"},
		{Family: "ipv6", Hook: "prerouting", Table: "raw"},
		{Family: "ipv6", Hook: "input", Table: "filter"},
		{Family: "ipv4", Hook: "forward", Table: "filter"},
		{Family: "ipv4", Hook: "output", Table: "filter"},
		{Family: "ipv6", Hook: "forward", Table: "filter"},
	}
	for _, key := range chainOrder {
		chain := fw.Chains[key]
		c := b.at(fmt.Sprintf("firewall %s %s %s", key.Family, key.Hook, key.Table))
		c.set("default-action", chain.DefaultAction)
		for _, rule := range chain.Rules {
			r := c.at(fmt.Sprintf("rule %d", rule.RuleNumber))
			r.set("action", rule.Action)
			r.set("description", rule.Description)
			r.ifSet("inbound-interface name", rule.InboundInterface)
			r.ifSet("inbound-interface group", rule.InboundInterfaceGroup)
			if rule.SourceGroupType != "" && rule.SourceGroupName != "" {
				r.set("source group "+rule.SourceGroupType, rule.SourceGroupName)
			}
			r.ifSet("outbound-interface name", rule.OutboundInterface)
			r.ifSet("outbound-interface group", rule.OutboundInterfaceGroup)
			r.ifSet("protocol", rule.Protocol)
			r.ifSet("source address", rule.SourceAddress)
			r.ifSet("source port", rule.SourcePort)
			r.ifSet("destination address", rule.DestinationAddress)
			if rule.DestinationGroupType != "" && rule.DestinationGroupName != "" {
				r.set("destination group "+rule.DestinationGroupType, rule.DestinationGroupName)
			}
			r.ifSet("destination port", rule.DestinationPort)
		}
	}
	return b.lines
}
