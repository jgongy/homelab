package config

// FirewallSourceConfig aggregates loaded YAML files under config/firewall/.
type FirewallSourceConfig struct {
	Groups     FirewallGroupsFile
	Prerouting FirewallChainFile
	Input      FirewallChainFile
	Output     FirewallChainFile
	Forward    []ForwardPolicyFile
}

// FirewallGroupsFile models firewall/groups.yaml.
type FirewallGroupsFile struct {
	GlobalOptions             GlobalOptionsConfig            `yaml:"global_options"`
	ForwardDefaultAction      string                         `yaml:"forward_default_action"`
	NetworkGroups             OrderedMap[NetworkGroupSpec]   `yaml:"network_groups"`
	IPv6NetworkGroups         OrderedMap[NetworkGroupSpec]   `yaml:"ipv6_network_groups"`
	AddressGroups             OrderedMap[AddressGroupSpec]   `yaml:"address_groups"`
	DerivedInterfaceGroupDesc OrderedMap[string]             `yaml:"derived_interface_group_descriptions"`
	InterfaceGroups           OrderedMap[InterfaceGroupSpec] `yaml:"interface_groups"`
}

// GlobalOptionsConfig models firewall global state-policy options.
type GlobalOptionsConfig struct {
	StatePolicy StatePolicyConfig `yaml:"state_policy"`
}

// StatePolicyConfig models established/related/invalid conntrack actions.
type StatePolicyConfig struct {
	Established string `yaml:"established"`
	Related     string `yaml:"related"`
	Invalid     string `yaml:"invalid"`
}

// NetworkGroupSpec models a CIDR network group.
type NetworkGroupSpec struct {
	Description string   `yaml:"description"`
	Networks    []string `yaml:"networks"`
}

// AddressGroupSpec models dual-stack or single-stack address group entries.
type AddressGroupSpec struct {
	IPv4 *AddressGroupFamily `yaml:"ipv4"`
	IPv6 *AddressGroupFamily `yaml:"ipv6"`
}

// AddressGroupFamily models one family's members and included address groups.
type AddressGroupFamily struct {
	Description   string   `yaml:"description"`
	IncludeGroups []string `yaml:"include_groups"`
	Members       []string `yaml:"members"`
}

// InterfaceGroupSpec models an explicit firewall interface group.
type InterfaceGroupSpec struct {
	Description string   `yaml:"description"`
	Interfaces  []string `yaml:"interfaces"`
}

// FirewallChainFile models firewall/input.yaml and firewall/output.yaml.
type FirewallChainFile struct {
	DefaultAction string     `yaml:"default_action"`
	Rules         []RuleSpec `yaml:"rules"`
}

// ForwardRulesFile models the strict schema inside firewall/forward/NN-*.yaml.
type ForwardRulesFile struct {
	Rules []RuleSpec `yaml:"rules"`
}

// ForwardPolicyFile binds a forward policy filename to its loaded rules.
type ForwardPolicyFile struct {
	Filename string
	Rules    []RuleSpec
}

// RuleSpec models a single declarative IPv4/IPv6 firewall rule entry.
type RuleSpec struct {
	Action                 string       `yaml:"action"`
	Families               []string     `yaml:"families"`
	Description            FamilyString `yaml:"description"`
	InboundInterface       *string      `yaml:"inbound_interface"`
	InboundInterfaceGroup  *string      `yaml:"inbound_interface_group"`
	OutboundInterface      *string      `yaml:"outbound_interface"`
	OutboundInterfaceGroup *string      `yaml:"outbound_interface_group"`
	Protocol               FamilyString `yaml:"protocol"`
	Source                 FamilyString `yaml:"source"`
	SourceGroup            FamilyString `yaml:"source_group"`
	Destination            FamilyString `yaml:"destination"`
	DestinationGroup       FamilyString `yaml:"destination_group"`
	SourcePort             PortSpec     `yaml:"source_port"`
	DestinationPort        PortSpec     `yaml:"destination_port"`
}
