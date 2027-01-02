package firewall

import (
	"fmt"
	"net/netip"
	"slices"
	"strconv"
	"strings"

	"github.com/google/shlex"
	"github.com/jackie/homelab/vyos/internal/config"
)

// Packet describes a synthetic packet evaluated by Simulator.
type Packet struct {
	Family            string
	Chain             string
	InboundInterface  string
	OutboundInterface string
	Protocol          string
	SourceIP          string
	DestinationIP     string
	SourcePort        int
	DestinationPort   int
}

// Decision captures the verdict, matched rule number (when HasRule is true), and reason.
type Decision struct {
	Action      string
	RuleNumber  int
	HasRule     bool
	Description string
}

// Simulator evaluates Packet headers against a compiled Config AST in rule-number order.
type Simulator struct {
	Firewall *Config
}

// NewSimulator constructs a Simulator for a compiled firewall Config.
func NewSimulator(fw *Config) *Simulator {
	return &Simulator{Firewall: fw}
}

// ResolveRuleInterfaces returns the set of interfaces matched by an exact name or group, or nil for any.
func ResolveRuleInterfaces(exactInterface, groupName string, fw *Config) map[string]struct{} {
	if exactInterface != "" {
		return map[string]struct{}{exactInterface: {}}
	}
	if groupName != "" {
		entry := fw.InterfaceGroups.Values[groupName]
		result := make(map[string]struct{}, len(entry.Members))
		for _, member := range entry.Members {
			result[member] = struct{}{}
		}
		return result
	}
	return nil
}

// Evaluate returns the first matching rule's Decision, or the chain's default-action.
func (s *Simulator) Evaluate(pkt Packet) (Decision, error) {
	table := "filter"
	if pkt.Chain == "prerouting" {
		table = "raw"
	}
	chainKey := ChainKey{Family: pkt.Family, Hook: pkt.Chain, Table: table}
	chain, ok := s.Firewall.Chains[chainKey]
	if !ok {
		return Decision{}, fmt.Errorf("unknown firewall chain (%s, %s, %s)", pkt.Family, pkt.Chain, table)
	}
	for _, rule := range chain.Rules {
		matched, err := s.ruleMatches(rule, pkt)
		if err != nil {
			return Decision{}, err
		}
		if matched {
			return Decision{
				Action:      rule.Action,
				RuleNumber:  rule.RuleNumber,
				HasRule:     true,
				Description: rule.Description,
			}, nil
		}
	}
	return Decision{
		Action:      chain.DefaultAction,
		Description: "default-action " + chain.DefaultAction,
	}, nil
}

func (s *Simulator) ruleMatches(rule Rule, pkt Packet) (bool, error) {
	if !interfaceMatches(pkt.InboundInterface, rule.InboundInterface, rule.InboundInterfaceGroup, s.Firewall) {
		return false, nil
	}
	if !interfaceMatches(pkt.OutboundInterface, rule.OutboundInterface, rule.OutboundInterfaceGroup, s.Firewall) {
		return false, nil
	}
	if protos := config.ExpandProtocols(rule.Protocol, pkt.Family); protos != nil {
		if pkt.Protocol == "" || !slices.Contains(protos, pkt.Protocol) {
			return false, nil
		}
	}
	if rule.SourcePort != "" {
		ranges, err := config.ParsePortRanges(&rule.SourcePort, "source_port")
		if err != nil {
			return false, err
		}
		if !config.PortMatches(ranges, pkt.SourcePort) {
			return false, nil
		}
	}
	if rule.DestinationPort != "" {
		ranges, err := config.ParsePortRanges(&rule.DestinationPort, "destination_port")
		if err != nil {
			return false, err
		}
		if !config.PortMatches(ranges, pkt.DestinationPort) {
			return false, nil
		}
	}
	srcOK, err := ipMatches(pkt.SourceIP, rule.SourceAddress, rule.SourceGroupType, rule.SourceGroupName, pkt.Family, s.Firewall)
	if err != nil || !srcOK {
		return false, err
	}
	return ipMatches(pkt.DestinationIP, rule.DestinationAddress, rule.DestinationGroupType, rule.DestinationGroupName, pkt.Family, s.Firewall)
}

func interfaceMatches(pktIface, exactIface, groupName string, fw *Config) bool {
	allowed := ResolveRuleInterfaces(exactIface, groupName, fw)
	if allowed == nil {
		return true
	}
	if pktIface == "" {
		return false
	}
	_, ok := allowed[pktIface]
	return ok
}

func ipMatches(pktIP, exactAddr, groupType, groupName, family string, fw *Config) (bool, error) {
	if exactAddr == "" && groupName == "" {
		return true, nil
	}
	if pktIP == "" {
		return false, nil
	}
	addr, err := netip.ParseAddr(pktIP)
	if err != nil {
		return false, fmt.Errorf("invalid packet IP %q: %w", pktIP, err)
	}
	if exactAddr != "" {
		prefix, err := config.ParseAddrOrPrefix(exactAddr)
		if err != nil {
			return false, err
		}
		return prefix.Contains(addr), nil
	}
	bareName, negated := strings.CutPrefix(groupName, "!")
	entry, ok := fw.LookupGroup(groupType, bareName, family)
	if !ok {
		return false, fmt.Errorf("unknown %s group %q", family, bareName)
	}
	matched := false
	for _, member := range entry.Members {
		prefix, err := config.ParseAddrOrPrefix(member)
		if err != nil {
			return false, err
		}
		if prefix.Contains(addr) {
			matched = true
			break
		}
	}
	if negated {
		return !matched, nil
	}
	return matched, nil
}

// LookupGroup returns a compiled address-group or network-group entry by type, name, and address family.
func (c *Config) LookupGroup(groupType, bareName, family string) (GroupEntry, bool) {
	switch {
	case groupType == "address-group" && family == "ipv4":
		return c.AddressGroups.Get(bareName)
	case groupType == "address-group":
		return c.IPv6AddressGroups.Get(bareName)
	case family == "ipv4":
		return c.NetworkGroups.Get(bareName)
	default:
		return c.IPv6NetworkGroups.Get(bareName)
	}
}

// ParseVyOSLines reconstructs a Config AST from rendered `set firewall ...` CLI commands.
func ParseVyOSLines(lines []string) (*Config, error) {
	var statePolicy config.StatePolicyConfig
	groups := map[string]*config.OrderedMap[GroupEntry]{
		"network-group":      {},
		"ipv6-network-group": {},
		"address-group":      {},
		"ipv6-address-group": {},
		"interface-group":    {},
	}
	chainDefaults := make(map[ChainKey]string)
	rawRules := make(map[ChainKey]map[int]*Rule)

	for _, rawLine := range lines {
		trimmed := strings.TrimSpace(rawLine)
		if trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}
		tokens, err := shlex.Split(trimmed)
		if err != nil {
			return nil, fmt.Errorf("parsing line %q: %w", trimmed, err)
		}
		if len(tokens) < 4 || tokens[0] != "set" || tokens[1] != "firewall" {
			continue
		}
		rest := tokens[2:]
		switch {
		case len(rest) == 5 && rest[0] == "global-options" && rest[1] == "state-policy" && rest[3] == "action":
			assignStatePolicy(&statePolicy, rest[2], rest[4])
		case rest[0] == "group" && len(rest) >= 5 && groups[rest[1]] != nil:
			entry, _ := groups[rest[1]].Get(rest[2])
			if rest[3] == "description" {
				entry.Description = rest[4]
			} else {
				entry.Members = append(entry.Members, rest[4])
			}
			groups[rest[1]].Set(rest[2], entry)
		case len(rest) >= 5 && (rest[0] == "ipv4" || rest[0] == "ipv6") && (rest[2] == "filter" || rest[2] == "raw"):
			key := ChainKey{Family: rest[0], Hook: rest[1], Table: rest[2]}
			if rest[3] == "default-action" {
				chainDefaults[key] = rest[4]
			} else if rest[3] == "rule" && len(rest) >= 7 {
				ruleNum, err := strconv.Atoi(rest[4])
				if err != nil {
					return nil, fmt.Errorf("invalid rule number in %q: %w", trimmed, err)
				}
				if rawRules[key] == nil {
					rawRules[key] = make(map[int]*Rule)
				}
				ruleObj := rawRules[key][ruleNum]
				if ruleObj == nil {
					ruleObj = &Rule{RuleNumber: ruleNum}
					rawRules[key][ruleNum] = ruleObj
				}
				applyParsedRuleAttr(ruleObj, rest[5:])
			}
		}
	}

	chains := make(map[ChainKey]Chain, len(chainDefaults))
	for key, defaultAction := range chainDefaults {
		ruleMap := rawRules[key]
		nums := make([]int, 0, len(ruleMap))
		for n := range ruleMap {
			nums = append(nums, n)
		}
		slices.Sort(nums)
		rules := make([]Rule, 0, len(nums))
		for _, n := range nums {
			rules = append(rules, *ruleMap[n])
		}
		chains[key] = Chain{Family: key.Family, Hook: key.Hook, Table: key.Table, DefaultAction: defaultAction, Rules: rules}
	}
	return &Config{
		StatePolicy:       statePolicy,
		NetworkGroups:     *groups["network-group"],
		IPv6NetworkGroups: *groups["ipv6-network-group"],
		AddressGroups:     *groups["address-group"],
		IPv6AddressGroups: *groups["ipv6-address-group"],
		InterfaceGroups:   *groups["interface-group"],
		Chains:            chains,
	}, nil
}

func assignStatePolicy(policy *config.StatePolicyConfig, key, action string) {
	switch key {
	case "established":
		policy.Established = action
	case "related":
		policy.Related = action
	case "invalid":
		policy.Invalid = action
	}
}

func applyParsedRuleAttr(rule *Rule, tokens []string) {
	switch {
	case len(tokens) == 2 && tokens[0] == "action":
		rule.Action = tokens[1]
	case len(tokens) == 2 && tokens[0] == "description":
		rule.Description = tokens[1]
	case len(tokens) == 2 && tokens[0] == "protocol":
		rule.Protocol = tokens[1]
	case len(tokens) >= 3 && tokens[0] == "inbound-interface" && tokens[1] == "name":
		rule.InboundInterface = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "inbound-interface" && tokens[1] == "group":
		rule.InboundInterfaceGroup = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "outbound-interface" && tokens[1] == "name":
		rule.OutboundInterface = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "outbound-interface" && tokens[1] == "group":
		rule.OutboundInterfaceGroup = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "source" && tokens[1] == "address":
		rule.SourceAddress = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "source" && tokens[1] == "port":
		rule.SourcePort = tokens[2]
	case len(tokens) == 4 && tokens[0] == "source" && tokens[1] == "group":
		rule.SourceGroupType = tokens[2]
		rule.SourceGroupName = tokens[3]
	case len(tokens) >= 3 && tokens[0] == "destination" && tokens[1] == "address":
		rule.DestinationAddress = tokens[2]
	case len(tokens) >= 3 && tokens[0] == "destination" && tokens[1] == "port":
		rule.DestinationPort = tokens[2]
	case len(tokens) == 4 && tokens[0] == "destination" && tokens[1] == "group":
		rule.DestinationGroupType = tokens[2]
		rule.DestinationGroupName = tokens[3]
	}
}
