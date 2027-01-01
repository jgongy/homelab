package lint

import (
	"fmt"
	"net/netip"
	"slices"
	"strings"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
	"go4.org/netipx"
)

var (
	universeV4 = netip.MustParsePrefix("0.0.0.0/0")
	universeV6 = netip.MustParsePrefix("::/0")
)

func checkFirewallDefaults(hostName string, fw *firewall.Config, errs *[]string) {
	expected := config.StatePolicyConfig{Established: "accept", Related: "accept", Invalid: "drop"}
	if fw.StatePolicy != expected {
		*errs = append(*errs, fmt.Sprintf("[%s] global_options state_policy must be %+v, got %+v", hostName, expected, fw.StatePolicy))
	}
	for _, key := range []firewall.ChainKey{
		{Family: "ipv4", Hook: "input", Table: "filter"},
		{Family: "ipv6", Hook: "input", Table: "filter"},
		{Family: "ipv4", Hook: "forward", Table: "filter"},
		{Family: "ipv6", Hook: "forward", Table: "filter"},
	} {
		if fw.Chains[key].DefaultAction != "drop" {
			*errs = append(*errs, fmt.Sprintf("[%s] chain (%s, %s, %s) default_action must be 'drop'", hostName, key.Family, key.Hook, key.Table))
		}
	}
	for _, key := range []firewall.ChainKey{
		{Family: "ipv6", Hook: "prerouting", Table: "raw"},
		{Family: "ipv4", Hook: "output", Table: "filter"},
	} {
		if fw.Chains[key].DefaultAction != "accept" {
			*errs = append(*errs, fmt.Sprintf("[%s] chain (%s, %s, %s) default_action must be 'accept'", hostName, key.Family, key.Hook, key.Table))
		}
	}
}

func checkFirewallGroups(hostName string, fw *firewall.Config, validIfs map[string]struct{}, errs *[]string) {
	for _, name := range fw.InterfaceGroups.Keys {
		entry := fw.InterfaceGroups.Values[name]
		checkTrailingPeriod(entry.Description, fmt.Sprintf("[%s] interface-group %s", hostName, name), errs)
		for _, iface := range entry.Members {
			if _, ok := validIfs[iface]; !ok {
				*errs = append(*errs, fmt.Sprintf("[%s] interface-group %q references unknown interface %q", hostName, name, iface))
			}
		}
	}

	netChecks := []struct {
		kind   string
		isIPv4 bool
		groups config.OrderedMap[firewall.GroupEntry]
	}{
		{kind: "network-group", isIPv4: true, groups: fw.NetworkGroups},
		{kind: "ipv6-network-group", isIPv4: false, groups: fw.IPv6NetworkGroups},
	}
	for _, check := range netChecks {
		for _, name := range check.groups.Keys {
			entry := check.groups.Values[name]
			checkTrailingPeriod(entry.Description, fmt.Sprintf("[%s] %s %s", hostName, check.kind, name), errs)
			for _, cidr := range entry.Members {
				prefix, err := config.ParseAddrOrPrefix(cidr)
				if err != nil {
					*errs = append(*errs, fmt.Sprintf("[%s] %s %q invalid CIDR %q: %v", hostName, check.kind, name, cidr, err))
					continue
				}
				if prefix.Addr().Is4() != check.isIPv4 {
					*errs = append(*errs, fmt.Sprintf("[%s] %s %q CIDR %q mismatches address family", hostName, check.kind, name, cidr))
				}
			}
		}
	}

	for _, name := range fw.AddressGroups.Keys {
		checkTrailingPeriod(fw.AddressGroups.Values[name].Description, fmt.Sprintf("[%s] address-group %s", hostName, name), errs)
	}
	for _, name := range fw.IPv6AddressGroups.Keys {
		checkTrailingPeriod(fw.IPv6AddressGroups.Values[name].Description, fmt.Sprintf("[%s] ipv6-address-group %s", hostName, name), errs)
	}
}

func checkRulesAndShadowing(cfg *config.VyosConfig, hostName string, fw *firewall.Config, validIfs map[string]struct{}, errs *[]string) {
	type famGroup struct{ family, name string }
	usedAddrGroups := make(map[famGroup]bool)
	usedNetGroups := make(map[famGroup]bool)
	usedIfGroups := make(map[string]bool)

	chainKeys := []firewall.ChainKey{
		{Family: "ipv4", Hook: "input", Table: "filter"},
		{Family: "ipv6", Hook: "prerouting", Table: "raw"},
		{Family: "ipv6", Hook: "input", Table: "filter"},
		{Family: "ipv4", Hook: "forward", Table: "filter"},
		{Family: "ipv4", Hook: "output", Table: "filter"},
		{Family: "ipv6", Hook: "forward", Table: "filter"},
	}
	for _, key := range chainKeys {
		chain := fw.Chains[key]
		seenNums := make(map[int]bool)
		seenDescs := make(map[string]bool)

		for idx, rule := range chain.Rules {
			label := fmt.Sprintf("[%s] (%s %s) rule %d", hostName, key.Family, key.Hook, rule.RuleNumber)
			if seenNums[rule.RuleNumber] {
				*errs = append(*errs, label+": duplicate rule number")
			}
			seenNums[rule.RuleNumber] = true

			checkTrailingPeriod(rule.Description, label, errs)
			if seenDescs[rule.Description] {
				*errs = append(*errs, fmt.Sprintf("%s: duplicate description %q in chain", label, rule.Description))
			}
			seenDescs[rule.Description] = true

			validateRuleDetails(label, key.Family, rule, fw, validIfs, errs)

			if rule.InboundInterfaceGroup != "" {
				usedIfGroups[rule.InboundInterfaceGroup] = true
			}
			if rule.OutboundInterfaceGroup != "" {
				usedIfGroups[rule.OutboundInterfaceGroup] = true
			}
			for _, ref := range []struct{ kind, name string }{
				{rule.SourceGroupType, rule.SourceGroupName},
				{rule.DestinationGroupType, rule.DestinationGroupName},
			} {
				if ref.name == "" {
					continue
				}
				bare := strings.TrimPrefix(ref.name, "!")
				if ref.kind == "address-group" {
					usedAddrGroups[famGroup{key.Family, bare}] = true
				} else if ref.kind == "network-group" {
					usedNetGroups[famGroup{key.Family, bare}] = true
				}
			}

			for prevIdx := 0; prevIdx < idx; prevIdx++ {
				earlier := chain.Rules[prevIdx]
				subsumed, err := ruleSubsumes(earlier, rule, key.Family, fw)
				if err != nil {
					*errs = append(*errs, fmt.Sprintf("%s: subsumption check failed: %v", label, err))
					continue
				}
				if subsumed {
					*errs = append(*errs, fmt.Sprintf("%s: shadowed by earlier rule %d (%s)", label, earlier.RuleNumber, earlier.Description))
				}
			}
		}
	}

	// Propagate usage through nested include_groups compositions until fixed point.
	for changed := true; changed; {
		changed = false
		for _, name := range cfg.Firewall.Groups.AddressGroups.Keys {
			spec := cfg.Firewall.Groups.AddressGroups.Values[name]
			if spec.IPv4 != nil && usedAddrGroups[famGroup{"ipv4", name + "-v4"}] {
				for _, inc := range spec.IPv4.IncludeGroups {
					if !usedAddrGroups[famGroup{"ipv4", inc + "-v4"}] {
						usedAddrGroups[famGroup{"ipv4", inc + "-v4"}] = true
						changed = true
					}
				}
			}
			if spec.IPv6 != nil && usedAddrGroups[famGroup{"ipv6", name + "-v6"}] {
				for _, inc := range spec.IPv6.IncludeGroups {
					if !usedAddrGroups[famGroup{"ipv6", inc + "-v6"}] {
						usedAddrGroups[famGroup{"ipv6", inc + "-v6"}] = true
						changed = true
					}
				}
			}
		}
	}

	for _, name := range fw.AddressGroups.Keys {
		if !usedAddrGroups[famGroup{"ipv4", name}] {
			*errs = append(*errs, fmt.Sprintf("[%s] unused firewall address-group %q", hostName, name))
		}
	}
	for _, name := range fw.IPv6AddressGroups.Keys {
		if !usedAddrGroups[famGroup{"ipv6", name}] {
			*errs = append(*errs, fmt.Sprintf("[%s] unused firewall ipv6-address-group %q", hostName, name))
		}
	}
	for _, name := range fw.NetworkGroups.Keys {
		if !usedNetGroups[famGroup{"ipv4", name}] {
			*errs = append(*errs, fmt.Sprintf("[%s] unused firewall network-group %q", hostName, name))
		}
	}
	for _, name := range fw.IPv6NetworkGroups.Keys {
		if !usedNetGroups[famGroup{"ipv6", name}] {
			*errs = append(*errs, fmt.Sprintf("[%s] unused firewall ipv6-network-group %q", hostName, name))
		}
	}
	for _, name := range fw.InterfaceGroups.Keys {
		if !usedIfGroups[name] {
			*errs = append(*errs, fmt.Sprintf("[%s] unused firewall interface-group %q", hostName, name))
		}
	}
}

func validateRuleDetails(label, family string, rule firewall.Rule, fw *firewall.Config, validIfs map[string]struct{}, errs *[]string) {
	if rule.Protocol != "" {
		if _, ok := firewall.ValidProtocols[rule.Protocol]; !ok {
			*errs = append(*errs, fmt.Sprintf("%s: invalid protocol %q", label, rule.Protocol))
		}
	}
	if rule.SourcePort != "" || rule.DestinationPort != "" {
		if _, ok := firewall.PortProtocols[rule.Protocol]; !ok {
			*errs = append(*errs, fmt.Sprintf("%s: ports require tcp/udp/tcp_udp protocol, got %q", label, rule.Protocol))
		}
		if rule.SourcePort != "" {
			if _, err := config.ParsePortRanges(&rule.SourcePort, label+".source_port"); err != nil {
				*errs = append(*errs, err.Error())
			}
		}
		if rule.DestinationPort != "" {
			if _, err := config.ParsePortRanges(&rule.DestinationPort, label+".destination_port"); err != nil {
				*errs = append(*errs, err.Error())
			}
		}
	}
	for _, iface := range []string{rule.InboundInterface, rule.OutboundInterface} {
		if iface != "" {
			if _, ok := validIfs[iface]; !ok {
				*errs = append(*errs, fmt.Sprintf("%s: unknown interface %q", label, iface))
			}
		}
	}
	for _, ifGroup := range []string{rule.InboundInterfaceGroup, rule.OutboundInterfaceGroup} {
		if ifGroup != "" {
			if _, ok := fw.InterfaceGroups.Get(ifGroup); !ok {
				*errs = append(*errs, fmt.Sprintf("%s: unknown interface-group %q", label, ifGroup))
			}
		}
	}
	for _, check := range []struct{ attr, val string }{{"source", rule.SourceAddress}, {"destination", rule.DestinationAddress}} {
		if check.val == "" {
			continue
		}
		prefix, err := config.ParseAddrOrPrefix(check.val)
		if err != nil {
			*errs = append(*errs, fmt.Sprintf("%s: invalid %s %q: %v", label, check.attr, check.val, err))
			continue
		}
		if (family == "ipv4" && !prefix.Addr().Is4()) || (family == "ipv6" && !prefix.Addr().Is6()) {
			*errs = append(*errs, fmt.Sprintf("%s: %s %q mismatches %s", label, check.attr, check.val, family))
		}
	}
}

func ruleSubsumes(earlier, later firewall.Rule, family string, fw *firewall.Config) (bool, error) {
	if !ifaceSubset(
		firewall.ResolveRuleInterfaces(later.InboundInterface, later.InboundInterfaceGroup, fw),
		firewall.ResolveRuleInterfaces(earlier.InboundInterface, earlier.InboundInterfaceGroup, fw),
	) {
		return false, nil
	}
	if !ifaceSubset(
		firewall.ResolveRuleInterfaces(later.OutboundInterface, later.OutboundInterfaceGroup, fw),
		firewall.ResolveRuleInterfaces(earlier.OutboundInterface, earlier.OutboundInterfaceGroup, fw),
	) {
		return false, nil
	}
	if !protoSubset(config.ExpandProtocols(later.Protocol, family), config.ExpandProtocols(earlier.Protocol, family)) {
		return false, nil
	}
	if ok, err := portSubset(later.SourcePort, earlier.SourcePort); err != nil || !ok {
		return false, err
	}
	if ok, err := portSubset(later.DestinationPort, earlier.DestinationPort); err != nil || !ok {
		return false, err
	}
	srcWide, err := ruleIPSet(earlier.SourceAddress, earlier.SourceGroupType, earlier.SourceGroupName, family, fw)
	if err != nil {
		return false, err
	}
	srcNarrow, err := ruleIPSet(later.SourceAddress, later.SourceGroupType, later.SourceGroupName, family, fw)
	if err != nil {
		return false, err
	}
	if !ipSetSubset(srcNarrow, srcWide) {
		return false, nil
	}
	dstWide, err := ruleIPSet(earlier.DestinationAddress, earlier.DestinationGroupType, earlier.DestinationGroupName, family, fw)
	if err != nil {
		return false, err
	}
	dstNarrow, err := ruleIPSet(later.DestinationAddress, later.DestinationGroupType, later.DestinationGroupName, family, fw)
	if err != nil {
		return false, err
	}
	return ipSetSubset(dstNarrow, dstWide), nil
}

func ifaceSubset(narrow, wide map[string]struct{}) bool {
	if wide == nil {
		return true
	}
	if narrow == nil {
		return false
	}
	for k := range narrow {
		if _, ok := wide[k]; !ok {
			return false
		}
	}
	return true
}

func protoSubset(narrow, wide []string) bool {
	if wide == nil {
		return true
	}
	if narrow == nil {
		return false
	}
	for _, p := range narrow {
		if !slices.Contains(wide, p) {
			return false
		}
	}
	return true
}

func portSubset(narrowSpec, wideSpec string) (bool, error) {
	if wideSpec == "" {
		return true, nil
	}
	if narrowSpec == "" {
		return false, nil
	}
	narrow, err := config.ParsePortRanges(&narrowSpec, "narrow")
	if err != nil {
		return false, err
	}
	wide, err := config.ParsePortRanges(&wideSpec, "wide")
	if err != nil {
		return false, err
	}
	for _, nr := range narrow {
		covered := false
		for _, wr := range wide {
			if wr.Low <= nr.Low && nr.High <= wr.High {
				covered = true
				break
			}
		}
		if !covered {
			return false, nil
		}
	}
	return true, nil
}

func ruleIPSet(exactAddr, groupType, groupName, family string, fw *firewall.Config) (*netipx.IPSet, error) {
	if exactAddr == "" && groupName == "" {
		return nil, nil
	}
	var builder netipx.IPSetBuilder
	if exactAddr != "" {
		prefix, err := config.ParseAddrOrPrefix(exactAddr)
		if err != nil {
			return nil, err
		}
		builder.AddPrefix(prefix)
		return builder.IPSet()
	}

	bareName, negated := strings.CutPrefix(groupName, "!")
	var entry firewall.GroupEntry
	var ok bool
	switch {
	case groupType == "address-group" && family == "ipv4":
		entry, ok = fw.AddressGroups.Get(bareName)
	case groupType == "address-group":
		entry, ok = fw.IPv6AddressGroups.Get(bareName)
	case family == "ipv4":
		entry, ok = fw.NetworkGroups.Get(bareName)
	default:
		entry, ok = fw.IPv6NetworkGroups.Get(bareName)
	}
	if !ok {
		return nil, fmt.Errorf("unknown %s group %q", family, bareName)
	}
	for _, member := range entry.Members {
		prefix, err := config.ParseAddrOrPrefix(member)
		if err != nil {
			return nil, err
		}
		builder.AddPrefix(prefix)
	}
	memberSet, err := builder.IPSet()
	if err != nil {
		return nil, err
	}
	if !negated {
		return memberSet, nil
	}
	// Subtract from the family universe rather than calling Complement() so IPv4 and IPv6 stay isolated.
	var univ netipx.IPSetBuilder
	if family == "ipv4" {
		univ.AddPrefix(universeV4)
	} else {
		univ.AddPrefix(universeV6)
	}
	univ.RemoveSet(memberSet)
	return univ.IPSet()
}

func ipSetSubset(narrow, wide *netipx.IPSet) bool {
	if wide == nil {
		return true
	}
	if narrow == nil {
		return false
	}
	for _, r := range narrow.Ranges() {
		if !wide.ContainsRange(r) {
			return false
		}
	}
	return true
}
