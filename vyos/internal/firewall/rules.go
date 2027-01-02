package firewall

import (
	"cmp"
	"fmt"
	"slices"
	"strings"

	"github.com/jackie/homelab/vyos/internal/config"
)

// ChainOrder defines the canonical rendering and linting order for VyOS firewall chains.
var ChainOrder = []ChainKey{
	{Family: "ipv4", Hook: "input", Table: "filter"},
	{Family: "ipv6", Hook: "prerouting", Table: "raw"},
	{Family: "ipv6", Hook: "input", Table: "filter"},
	{Family: "ipv4", Hook: "forward", Table: "filter"},
	{Family: "ipv4", Hook: "output", Table: "filter"},
	{Family: "ipv6", Hook: "forward", Table: "filter"},
}

type compiledGroups struct {
	net4  config.OrderedMap[GroupEntry]
	net6  config.OrderedMap[GroupEntry]
	addr4 config.OrderedMap[GroupEntry]
	addr6 config.OrderedMap[GroupEntry]
}

// Compile turns loaded YAML firewall groups, input, output, and forward rules into a Config AST.
func Compile(cfg *config.VyosConfig, host config.HostContext) (*Config, error) {
	net4, err := buildNetworkGroups(cfg.Firewall.Groups.NetworkGroups, cfg, host)
	if err != nil {
		return nil, err
	}
	net6, err := buildNetworkGroups(cfg.Firewall.Groups.IPv6NetworkGroups, cfg, host)
	if err != nil {
		return nil, err
	}
	addr4, addr6, err := ExpandAddressGroups(cfg, host)
	if err != nil {
		return nil, err
	}
	ifGroups, err := DeriveInterfaceGroups(cfg)
	if err != nil {
		return nil, err
	}
	groups := compiledGroups{net4: net4, net6: net6, addr4: addr4, addr6: addr6}

	chainRules := make(map[ChainKey][]Rule, len(ChainOrder))
	for _, key := range ChainOrder {
		chainRules[key] = nil
	}

	compileList := func(rules []config.RuleSpec, hook, table string, startRule int, sourceFile string, upperBound int) error {
		for index, rawRule := range rules {
			ruleNumber := startRule + index*10
			label := fmt.Sprintf("%s[%d] (rule %d)", sourceFile, index, ruleNumber)
			if upperBound > 0 && ruleNumber >= upperBound {
				return fmt.Errorf("%s: rule number %d overflows band limit < %d", label, ruleNumber, upperBound)
			}
			if err := validateRuleSpec(rawRule, label); err != nil {
				return err
			}
			for _, family := range rawRule.Families {
				key := ChainKey{Family: family, Hook: hook, Table: table}
				if _, supported := chainRules[key]; !supported {
					return fmt.Errorf("%s: unsupported chain (%s, %s, %s)", label, family, hook, table)
				}
				compiled, err := compileRuleForFamily(rawRule, family, ruleNumber, label, sourceFile, cfg, host, groups)
				if err != nil {
					return err
				}
				chainRules[key] = append(chainRules[key], compiled)
			}
		}
		return nil
	}

	if err := compileList(cfg.Firewall.Prerouting.Rules, "prerouting", "raw", 10, "firewall/prerouting.yaml", 0); err != nil {
		return nil, err
	}
	if err := compileList(cfg.Firewall.Input.Rules, "input", "filter", 10, "firewall/input.yaml", 0); err != nil {
		return nil, err
	}
	if err := compileList(cfg.Firewall.Output.Rules, "output", "filter", 10, "firewall/output.yaml", 0); err != nil {
		return nil, err
	}
	bands, err := DeriveForwardBands(cfg.Firewall.Forward)
	if err != nil {
		return nil, err
	}
	for _, band := range bands {
		if err := compileList(band.Rules, "forward", "filter", band.StartRule, "firewall/forward/"+band.Filename, band.UpperBound); err != nil {
			return nil, err
		}
	}

	defaultActions := map[ChainKey]string{
		{Family: "ipv6", Hook: "prerouting", Table: "raw"}: cfg.Firewall.Prerouting.DefaultAction,
		{Family: "ipv4", Hook: "input", Table: "filter"}:   cfg.Firewall.Input.DefaultAction,
		{Family: "ipv6", Hook: "input", Table: "filter"}:   cfg.Firewall.Input.DefaultAction,
		{Family: "ipv4", Hook: "forward", Table: "filter"}: cfg.Firewall.Groups.ForwardDefaultAction,
		{Family: "ipv6", Hook: "forward", Table: "filter"}: cfg.Firewall.Groups.ForwardDefaultAction,
		{Family: "ipv4", Hook: "output", Table: "filter"}:  cfg.Firewall.Output.DefaultAction,
	}
	chains := make(map[ChainKey]Chain, len(chainRules))
	for key, rules := range chainRules {
		slices.SortFunc(rules, func(a, b Rule) int { return cmp.Compare(a.RuleNumber, b.RuleNumber) })
		chains[key] = Chain{
			Family:        key.Family,
			Hook:          key.Hook,
			Table:         key.Table,
			DefaultAction: defaultActions[key],
			Rules:         rules,
		}
	}

	return &Config{
		StatePolicy:       cfg.Firewall.Groups.GlobalOptions.StatePolicy,
		NetworkGroups:     net4,
		IPv6NetworkGroups: net6,
		AddressGroups:     addr4,
		IPv6AddressGroups: addr6,
		InterfaceGroups:   ifGroups,
		Chains:            chains,
	}, nil
}

func buildNetworkGroups(
	rawGroups config.OrderedMap[config.NetworkGroupSpec],
	cfg *config.VyosConfig,
	host config.HostContext,
) (config.OrderedMap[GroupEntry], error) {
	var out config.OrderedMap[GroupEntry]
	for _, name := range rawGroups.Keys {
		spec := rawGroups.Values[name]
		members := make([]string, 0, len(spec.Networks))
		for _, netSpec := range spec.Networks {
			resolved, err := config.ResolveReference(netSpec, cfg, host)
			if err != nil {
				return out, err
			}
			members = append(members, resolved)
		}
		out.Set(name, GroupEntry{Description: spec.Description, Members: members})
	}
	return out, nil
}

func validateRuleSpec(rule config.RuleSpec, label string) error {
	if rule.Action != "accept" && rule.Action != "drop" {
		return fmt.Errorf("%s: invalid action %q", label, rule.Action)
	}
	if len(rule.Families) == 0 {
		return fmt.Errorf("%s: missing or empty 'families'", label)
	}
	for _, fam := range rule.Families {
		if fam != "ipv4" && fam != "ipv6" {
			return fmt.Errorf("%s: invalid family %q", label, fam)
		}
	}
	if !rule.Description.IsSet() {
		return fmt.Errorf("%s: missing required field 'description'", label)
	}
	if rule.InboundInterface != nil && rule.InboundInterfaceGroup != nil {
		return fmt.Errorf("%s: inbound_interface and inbound_interface_group are mutually exclusive", label)
	}
	if rule.OutboundInterface != nil && rule.OutboundInterfaceGroup != nil {
		return fmt.Errorf("%s: outbound_interface and outbound_interface_group are mutually exclusive", label)
	}
	if rule.Source.IsSet() && rule.SourceGroup.IsSet() {
		return fmt.Errorf("%s: source and source_group are mutually exclusive", label)
	}
	if rule.Destination.IsSet() && rule.DestinationGroup.IsSet() {
		return fmt.Errorf("%s: destination and destination_group are mutually exclusive", label)
	}
	return nil
}

func resolveGroupReference(groupRef, family, context string, groups compiledGroups) (string, string, error) {
	baseName, negated := strings.CutPrefix(groupRef, "!")
	negPrefix := ""
	if negated {
		negPrefix = "!"
	}
	if family == "ipv4" {
		if _, ok := groups.net4.Get(baseName); ok {
			return "network-group", negPrefix + baseName, nil
		}
		if _, ok := groups.addr4.Get(baseName + "-v4"); ok {
			return "address-group", negPrefix + baseName + "-v4", nil
		}
	} else {
		if _, ok := groups.net6.Get(baseName); ok {
			return "network-group", negPrefix + baseName, nil
		}
		if _, ok := groups.addr6.Get(baseName + "-v6"); ok {
			return "address-group", negPrefix + baseName + "-v6", nil
		}
	}
	return "", "", fmt.Errorf("%s: unknown %s firewall group reference %q", context, family, groupRef)
}

func compileRuleForFamily(
	rawRule config.RuleSpec,
	family string,
	ruleNumber int,
	label, sourceFile string,
	cfg *config.VyosConfig,
	host config.HostContext,
	groups compiledGroups,
) (Rule, error) {
	desc, err := rawRule.Description.Resolve(family)
	if err != nil {
		return Rule{}, fmt.Errorf("%s.description: %w", label, err)
	}
	protocol, err := compileRuleProtocol(rawRule, family, label)
	if err != nil {
		return Rule{}, err
	}
	srcAddr, err := resolveOptionalAddress(rawRule.Source, family, label+".source", cfg, host)
	if err != nil {
		return Rule{}, err
	}
	dstAddr, err := resolveOptionalAddress(rawRule.Destination, family, label+".destination", cfg, host)
	if err != nil {
		return Rule{}, err
	}

	var srcGroupType, srcGroupName string
	if rawRule.SourceGroup.IsSet() {
		ref, err := rawRule.SourceGroup.Resolve(family)
		if err != nil {
			return Rule{}, fmt.Errorf("%s.source_group: %w", label, err)
		}
		srcGroupType, srcGroupName, err = resolveGroupReference(ref, family, label+".source_group", groups)
		if err != nil {
			return Rule{}, err
		}
	}
	var dstGroupType, dstGroupName string
	if rawRule.DestinationGroup.IsSet() {
		ref, err := rawRule.DestinationGroup.Resolve(family)
		if err != nil {
			return Rule{}, fmt.Errorf("%s.destination_group: %w", label, err)
		}
		dstGroupType, dstGroupName, err = resolveGroupReference(ref, family, label+".destination_group", groups)
		if err != nil {
			return Rule{}, err
		}
	}

	return Rule{
		RuleNumber:             ruleNumber,
		Action:                 rawRule.Action,
		Description:            desc,
		SourceFile:             sourceFile,
		InboundInterface:       derefString(rawRule.InboundInterface),
		InboundInterfaceGroup:  derefString(rawRule.InboundInterfaceGroup),
		OutboundInterface:      derefString(rawRule.OutboundInterface),
		OutboundInterfaceGroup: derefString(rawRule.OutboundInterfaceGroup),
		Protocol:               protocol,
		SourceAddress:          srcAddr,
		SourceGroupType:        srcGroupType,
		SourceGroupName:        srcGroupName,
		DestinationAddress:     dstAddr,
		DestinationGroupType:   dstGroupType,
		DestinationGroupName:   dstGroupName,
		SourcePort:             derefString(rawRule.SourcePort.Value),
		DestinationPort:        derefString(rawRule.DestinationPort.Value),
	}, nil
}

func compileRuleProtocol(rawRule config.RuleSpec, family, label string) (string, error) {
	if !rawRule.Protocol.IsSet() {
		return "", nil
	}
	protocol, err := rawRule.Protocol.Resolve(family)
	if err != nil {
		return "", fmt.Errorf("%s.protocol: %w", label, err)
	}
	if protocol == "icmp" && family == "ipv6" {
		if len(rawRule.Families) == 1 && rawRule.Families[0] == "ipv6" {
			return "", fmt.Errorf("%s: use 'ipv6-icmp' instead of 'icmp' on ipv6-only rules", label)
		}
		return "ipv6-icmp", nil
	}
	if protocol == "ipv6-icmp" && family == "ipv4" {
		return "", fmt.Errorf("%s: 'ipv6-icmp' is invalid in ipv4 rules", label)
	}
	return protocol, nil
}

func resolveOptionalAddress(
	field config.FamilyString,
	family, context string,
	cfg *config.VyosConfig,
	host config.HostContext,
) (string, error) {
	if !field.IsSet() {
		return "", nil
	}
	raw, err := field.Resolve(family)
	if err != nil {
		return "", fmt.Errorf("%s: %w", context, err)
	}
	return config.ResolveReference(raw, cfg, host)
}

func derefString(ptr *string) string {
	if ptr == nil {
		return ""
	}
	return *ptr
}
