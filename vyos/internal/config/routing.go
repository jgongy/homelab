package config

// RoutingConfig models routing.yaml (BFD, prefix lists, BGP, and static fallback routes).
type RoutingConfig struct {
	BFD          BFDConfig                    `yaml:"bfd"`
	PrefixLists  OrderedMap[PrefixListConfig] `yaml:"prefix_lists"`
	PrefixLists6 OrderedMap[PrefixListConfig] `yaml:"prefix_lists6"`
	BGP          BGPConfig                    `yaml:"bgp"`
	StaticRoutes StaticRoutesConfig           `yaml:"static_routes"`
}

// BFDConfig models the BFD timing profile.
type BFDConfig struct {
	Profile    string `yaml:"profile"`
	IntervalMS int    `yaml:"interval_ms"`
	Multiplier int    `yaml:"multiplier"`
}

// PrefixListConfig models an IPv4 or IPv6 policy prefix list.
type PrefixListConfig struct {
	Description string           `yaml:"description"`
	Rules       []PrefixListRule `yaml:"rules"`
}

// PrefixListRule models a single permit/deny prefix-list rule.
type PrefixListRule struct {
	Rule   int    `yaml:"rule"`
	Action string `yaml:"action"`
	Prefix string `yaml:"prefix"`
	LE     *int   `yaml:"le"`
}

// BGPConfig models VyOS BGP process settings and peer groups.
type BGPConfig struct {
	LocalAS      int                  `yaml:"local_as"`
	MaximumPaths int                  `yaml:"maximum_paths"`
	PeerGroups   []BGPPeerGroupConfig `yaml:"peer_groups"`
}

// BGPPeerGroupConfig groups BGP neighbors sharing AS, timers, BFD profile, and policy lists.
type BGPPeerGroupConfig struct {
	Name             string          `yaml:"name"`
	AddressFamily    string          `yaml:"address_family"`
	RemoteAS         int             `yaml:"remote_as"`
	UpdateSource     string          `yaml:"update_source"`
	Interface        string          `yaml:"interface"`
	BFDProfile       string          `yaml:"bfd_profile"`
	Keepalive        int             `yaml:"keepalive"`
	Holdtime         int             `yaml:"holdtime"`
	ImportPrefixList string          `yaml:"import_prefix_list"`
	ExportPrefixList string          `yaml:"export_prefix_list"`
	Peers            []BGPPeerConfig `yaml:"peers"`
}

// BGPPeerConfig models an individual BGP neighbor.
type BGPPeerConfig struct {
	Address     string `yaml:"address"`
	Description string `yaml:"description"`
}

// StaticRoutesConfig models IPv4 and IPv6 static routes.
type StaticRoutesConfig struct {
	IPv4 []StaticRouteConfig `yaml:"ipv4"`
	IPv6 []StaticRouteConfig `yaml:"ipv6"`
}

// StaticRouteConfig models one fallback static route.
type StaticRouteConfig struct {
	Prefix   string `yaml:"prefix"`
	NextHop  string `yaml:"next_hop"`
	Distance int    `yaml:"distance"`
}

// WireGuardConfig models wireguard.yaml.
type WireGuardConfig struct {
	Interfaces OrderedMap[WireGuardInterfaceConfig] `yaml:"interfaces"`
}

// WireGuardInterfaceConfig models one WireGuard tunnel interface and its peers.
type WireGuardInterfaceConfig struct {
	Description   string                `yaml:"description"`
	Port          int                   `yaml:"port"`
	MTU           int                   `yaml:"mtu"`
	Addresses     []string              `yaml:"addresses"`
	SecretSection string                `yaml:"secret_section"`
	Peers         []WireGuardPeerConfig `yaml:"peers"`
}

// WireGuardPeerConfig models non-secret WireGuard peer metadata.
type WireGuardPeerConfig struct {
	Name                string   `yaml:"name"`
	SecretKey           string   `yaml:"secret_key"`
	Description         string   `yaml:"description"`
	HasEndpoint         bool     `yaml:"has_endpoint"`
	Port                *int     `yaml:"port"`
	PersistentKeepalive *int     `yaml:"persistent_keepalive"`
	AllowedIPs          []string `yaml:"allowed_ips"`
}
