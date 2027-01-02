// Package firewall compiles declarative VyOS firewall rules and simulates packet evaluation.
package firewall

import (
	"cmp"
	"fmt"
	"net/netip"
	"regexp"
	"slices"
	"strconv"

	"github.com/jackie/homelab/vyos/internal/config"
)

var (
	forwardFilenameRE = regexp.MustCompile(`^(\d{2})-.+\.yaml$`)

	// ValidProtocols lists protocols permitted by the firewall rule compiler and linter.
	ValidProtocols = map[string]struct{}{
		"tcp": {}, "udp": {}, "tcp_udp": {}, "icmp": {}, "ipv6-icmp": {}, "vrrp": {},
	}
	// PortProtocols lists protocols that support TCP/UDP source or destination ports.
	PortProtocols = map[string]struct{}{
		"tcp": {}, "udp": {}, "tcp_udp": {},
	}
)

// ChainKey identifies one (address-family, netfilter-hook, table) VyOS firewall chain.
type ChainKey struct {
	Family string
	Hook   string
	Table  string
}

// GroupEntry stores the description and ordered members of a compiled firewall group.
type GroupEntry struct {
	Description string
	Members     []string
}

// ForwardBand represents one forward policy YAML file and its derived rule number range.
type ForwardBand struct {
	Filename   string
	StartRule  int
	UpperBound int
	Rules      []config.RuleSpec
}

// Rule is a compiled single-family VyOS firewall filter rule.
type Rule struct {
	RuleNumber             int
	Action                 string
	Description            string
	SourceFile             string
	InboundInterface       string
	InboundInterfaceGroup  string
	OutboundInterface      string
	OutboundInterfaceGroup string
	Protocol               string
	SourceAddress          string
	SourceGroupType        string
	SourceGroupName        string
	DestinationAddress     string
	DestinationGroupType   string
	DestinationGroupName   string
	SourcePort             string
	DestinationPort        string
}

// Chain represents one compiled VyOS firewall chain sorted by rule number.
type Chain struct {
	Family        string
	Hook          string
	Table         string
	DefaultAction string
	Rules         []Rule
}

// Config is the compiled VyOS firewall AST across global options, groups, and chains.
type Config struct {
	StatePolicy       config.StatePolicyConfig
	NetworkGroups     config.OrderedMap[GroupEntry]
	IPv6NetworkGroups config.OrderedMap[GroupEntry]
	AddressGroups     config.OrderedMap[GroupEntry]
	IPv6AddressGroups config.OrderedMap[GroupEntry]
	InterfaceGroups   config.OrderedMap[GroupEntry]
	Chains            map[ChainKey]Chain
}

// DeriveInterfaceGroups builds internal-if and dhcp-if automatically and merges explicit groups.
func DeriveInterfaceGroups(cfg *config.VyosConfig) (config.OrderedMap[GroupEntry], error) {
	derivedDesc := cfg.Firewall.Groups.DerivedInterfaceGroupDesc
	internalMembers := make([]string, 0, len(cfg.Interfaces.VLANs)+cfg.WireGuard.Interfaces.Len())
	for _, vlan := range cfg.Interfaces.VLANs {
		internalMembers = append(internalMembers, fmt.Sprintf("eth0.%d", vlan.ID))
	}
	internalMembers = append(internalMembers, cfg.WireGuard.Interfaces.Keys...)

	dhcpMembers := make([]string, 0, len(cfg.Services.DHCPSubnets))
	for _, subnet := range cfg.Services.DHCPSubnets {
		dhcpMembers = append(dhcpMembers, fmt.Sprintf("eth0.%d", subnet.SubnetID))
	}

	var groups config.OrderedMap[GroupEntry]
	descInternal, _ := derivedDesc.Get("internal-if")
	groups.Set("internal-if", GroupEntry{Description: descInternal, Members: internalMembers})
	descDHCP, _ := derivedDesc.Get("dhcp-if")
	groups.Set("dhcp-if", GroupEntry{Description: descDHCP, Members: dhcpMembers})

	for _, name := range cfg.Firewall.Groups.InterfaceGroups.Keys {
		if _, dup := groups.Get(name); dup {
			return groups, fmt.Errorf("explicit interface group %q duplicates a derived group", name)
		}
		spec := cfg.Firewall.Groups.InterfaceGroups.Values[name]
		groups.Set(name, GroupEntry{
			Description: spec.Description,
			Members:     slices.Clone(spec.Interfaces),
		})
	}
	return groups, nil
}

// DeriveForwardBands validates NN-*.yaml forward filenames and assigns non-overlapping bands.
func DeriveForwardBands(files []config.ForwardPolicyFile) ([]ForwardBand, error) {
	type parsedFile struct {
		prefix    int
		filename  string
		startRule int
		rules     []config.RuleSpec
	}
	seen := make(map[int]string, len(files))
	parsed := make([]parsedFile, 0, len(files))
	for _, file := range files {
		match := forwardFilenameRE.FindStringSubmatch(file.Filename)
		if match == nil {
			return nil, fmt.Errorf("forward policy filename %q must match '<NN>-<name>.yaml'", file.Filename)
		}
		prefixNum, err := strconv.Atoi(match[1])
		if err != nil {
			return nil, fmt.Errorf("parsing forward band prefix %q: %w", file.Filename, err)
		}
		if prev, exists := seen[prefixNum]; exists {
			return nil, fmt.Errorf("duplicate forward band prefix %02d in %q and %q", prefixNum, prev, file.Filename)
		}
		seen[prefixNum] = file.Filename
		startRule := prefixNum * 100
		if prefixNum == 0 {
			startRule = 10
		}
		parsed = append(parsed, parsedFile{
			prefix:    prefixNum,
			filename:  file.Filename,
			startRule: startRule,
			rules:     file.Rules,
		})
	}
	slices.SortFunc(parsed, func(a, b parsedFile) int { return cmp.Compare(a.prefix, b.prefix) })

	bands := make([]ForwardBand, 0, len(parsed))
	for i, item := range parsed {
		upperBound := 10000
		if i+1 < len(parsed) {
			upperBound = parsed[i+1].startRule
		}
		bands = append(bands, ForwardBand{
			Filename:   item.filename,
			StartRule:  item.startRule,
			UpperBound: upperBound,
			Rules:      item.rules,
		})
	}
	return bands, nil
}

// ExpandAddressGroups expands ranges and include_groups DAGs for all IPv4 and IPv6 address groups.
func ExpandAddressGroups(
	cfg *config.VyosConfig,
	host config.HostContext,
) (config.OrderedMap[GroupEntry], config.OrderedMap[GroupEntry], error) {
	rawGroups := cfg.Firewall.Groups.AddressGroups
	type cacheKey struct{ name, family string }
	cache := make(map[cacheKey][]string)
	inProgress := make(map[cacheKey]bool)

	var expandFamily func(name, family string) ([]string, error)
	expandFamily = func(name, family string) ([]string, error) {
		key := cacheKey{name: name, family: family}
		if cached, ok := cache[key]; ok {
			return cached, nil
		}
		if inProgress[key] {
			return nil, fmt.Errorf("cyclic include_groups detected for address group %q", name)
		}
		spec, ok := rawGroups.Get(name)
		if !ok {
			return nil, fmt.Errorf("unknown address group %q", name)
		}
		famSpec := spec.IPv4
		if family == "ipv6" {
			famSpec = spec.IPv6
		}
		if famSpec == nil {
			return nil, fmt.Errorf("address group %q has no %s section", name, family)
		}

		inProgress[key] = true
		var members []string
		seen := make(map[string]struct{})
		addUnique := func(addr string) {
			if _, exists := seen[addr]; !exists {
				seen[addr] = struct{}{}
				members = append(members, addr)
			}
		}

		for _, included := range famSpec.IncludeGroups {
			incMembers, err := expandFamily(included, family)
			if err != nil {
				return nil, err
			}
			for _, addr := range incMembers {
				addUnique(addr)
			}
		}
		for _, rawMember := range famSpec.Members {
			expanded, err := config.ExpandIPRange(rawMember, cfg, host)
			if err != nil {
				return nil, err
			}
			for _, addrStr := range expanded {
				parsed, err := netip.ParseAddr(addrStr)
				if err != nil {
					return nil, err
				}
				if (family == "ipv4" && !parsed.Is4()) || (family == "ipv6" && !parsed.Is6()) {
					return nil, fmt.Errorf("address %q in %s.%s does not match %s", addrStr, name, family, family)
				}
				addUnique(addrStr)
			}
		}
		delete(inProgress, key)
		cache[key] = members
		return members, nil
	}

	var addr4, addr6 config.OrderedMap[GroupEntry]
	for _, name := range rawGroups.Keys {
		spec := rawGroups.Values[name]
		if spec.IPv4 != nil {
			members, err := expandFamily(name, "ipv4")
			if err != nil {
				return addr4, addr6, err
			}
			addr4.Set(name+"-v4", GroupEntry{Description: spec.IPv4.Description, Members: members})
		}
		if spec.IPv6 != nil {
			members, err := expandFamily(name, "ipv6")
			if err != nil {
				return addr4, addr6, err
			}
			addr6.Set(name+"-v6", GroupEntry{Description: spec.IPv6.Description, Members: members})
		}
	}
	return addr4, addr6, nil
}
