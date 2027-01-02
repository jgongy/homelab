package config

import "fmt"

// SystemConfig models system.yaml settings.
type SystemConfig struct {
	CutoverActive                 bool               `yaml:"cutover_active"`
	DomainName                    string             `yaml:"domain_name"`
	Timezone                      string             `yaml:"timezone"`
	UpgradeFailureRollbackMinutes int                `yaml:"upgrade_failure_rollback_minutes"`
	SSH                           SSHConfig          `yaml:"ssh"`
	NTP                           NTPConfig          `yaml:"ntp"`
	DynamicDNS                    DynamicDNSConfig   `yaml:"dynamic_dns"`
	NAT64                         NAT64Config        `yaml:"nat64"`
	Hosts                         OrderedMap[string] `yaml:"hosts"`
	Prefixes                      OrderedMap[string] `yaml:"prefixes"`
}

// SSHConfig models SSH daemon and admin key configuration.
type SSHConfig struct {
	AdminUser        string              `yaml:"admin_user"`
	PublicKeyName    string              `yaml:"public_key_name"`
	PublicKeyFile    string              `yaml:"public_key_file"`
	Port             int                 `yaml:"port"`
	ListenInterfaces []string            `yaml:"listen_interfaces"`
	DriftMonitor     *DriftMonitorConfig `yaml:"drift_monitor"`
}

// DriftMonitorConfig models the read-only operator SSH user for drift monitoring.
type DriftMonitorConfig struct {
	User             string   `yaml:"user"`
	OperatorGroup    string   `yaml:"operator_group"`
	AllowCommands    []string `yaml:"allow_commands"`
	PublicKeyName    string   `yaml:"public_key_name"`
	PublicKeyType    string   `yaml:"public_key_type"`
	PublicKeyData    string   `yaml:"public_key_data"`
	PublicKeyOptions string   `yaml:"public_key_options"`
}

// NTPConfig models NTP servers and client CIDR allowlist.
type NTPConfig struct {
	Servers            []string `yaml:"servers"`
	AllowedClientCIDRs []string `yaml:"allowed_client_cidrs"`
}

// DynamicDNSConfig models ddclient provider metadata (credentials live in SecretsConfig).
type DynamicDNSConfig struct {
	ProviderName string `yaml:"provider_name"`
	Description  string `yaml:"description"`
	Hostname     string `yaml:"hostname"`
	Zone         string `yaml:"zone"`
}

// NAT64Config models Jool NAT64 pool and prefix settings.
type NAT64Config struct {
	DummyInterface    string `yaml:"dummy_interface"`
	IPv4PoolAddress   string `yaml:"ipv4_pool_address"`
	IPv4PoolPortRange string `yaml:"ipv4_pool_port_range"`
	IPv6Prefix        string `yaml:"ipv6_prefix"`
}

// InterfacesConfig models interfaces.yaml.
type InterfacesConfig struct {
	WAN           WANConfig           `yaml:"wan"`
	VLANs         []VLANConfig        `yaml:"vlans"`
	Onboarding    OnboardingConfig    `yaml:"onboarding"`
	VRRPSyncGroup VRRPSyncGroupConfig `yaml:"vrrp_sync_group"`
}

// WANConfig models the upstream eth1 WAN interface and DHCPv6 prefix delegation.
type WANConfig struct {
	Interface         string `yaml:"interface"`
	Description       string `yaml:"description"`
	DHCPv6DUID        string `yaml:"dhcpv6_duid"`
	DHCPv6PDPrefixLen int    `yaml:"dhcpv6_pd_prefix_length"`
}

// VLANConfig models a managed eth0 VLAN subinterface and derived VRRP settings.
type VLANConfig struct {
	ID                   int     `yaml:"id"`
	Name                 string  `yaml:"name"`
	Description          string  `yaml:"description"`
	IPv4CIDR             string  `yaml:"ipv4_cidr"`
	IPv6CIDR             string  `yaml:"ipv6_cidr"`
	IPv6PDSLAID          *string `yaml:"ipv6_pd_sla_id"`
	RouterAdvertisements bool    `yaml:"router_advertisements"`
}

// HostIPs returns the host's configured IPv4 (when set) and IPv6 addresses on this VLAN.
func (v VLANConfig) HostIPs(offset string) ([]string, error) {
	ctx := fmt.Sprintf("VLAN %d", v.ID)
	var ips []string
	if v.IPv4CIDR != "" {
		v4, _, err := SplitIPv4Subnet(v.IPv4CIDR, ctx)
		if err != nil {
			return nil, err
		}
		ips = append(ips, v4+"."+offset)
	}
	v6, err := SplitIPv6Prefix(v.IPv6CIDR, ctx)
	if err != nil {
		return nil, err
	}
	return append(ips, v6+"::"+offset), nil
}

// OnboardingConfig models the untagged IPv6 network on eth0.
type OnboardingConfig struct {
	Description  string `yaml:"description"`
	IPv6CIDR     string `yaml:"ipv6_cidr"`
	VRRPIPv6VRID int    `yaml:"vrrp_ipv6_vrid"`
}

// VRRPSyncGroupConfig models the HA VRRP sync-group and transition script path.
type VRRPSyncGroupConfig struct {
	Name             string `yaml:"name"`
	TransitionScript string `yaml:"transition_script"`
}

// ServicesConfig models services.yaml (Kea DHCPv4, mDNS repeater, and conntrack-sync).
type ServicesConfig struct {
	DHCPSubnets   []DHCPSubnetConfig  `yaml:"dhcp_subnets"`
	MDNSRepeater  MDNSRepeaterConfig  `yaml:"mdns_repeater"`
	ConntrackSync ConntrackSyncConfig `yaml:"conntrack_sync"`
}

// ConntrackSyncConfig models HA connection tracking synchronization over management VLAN.
type ConntrackSyncConfig struct {
	AcceptProtocols       []string `yaml:"accept_protocols"`
	Interface             string   `yaml:"interface"`
	Port                  int      `yaml:"port"`
	StartupResync         bool     `yaml:"startup_resync"`
	StaticIgnoreAddresses []string `yaml:"static_ignore_addresses"`
}

// DHCPSubnetConfig models one shared-network subnet under Kea DHCPv4.
type DHCPSubnetConfig struct {
	Name           string              `yaml:"name"`
	SubnetID       int                 `yaml:"subnet_id"`
	CIDR           string              `yaml:"cidr"`
	Gateway        string              `yaml:"gateway"`
	Lease          int                 `yaml:"lease"`
	Ranges         []DHCPRangeConfig   `yaml:"ranges"`
	StaticMappings []DHCPStaticMapping `yaml:"static_mappings"`
}

// DHCPRangeConfig defines a dynamic DHCPv4 address pool range.
type DHCPRangeConfig struct {
	Start string `yaml:"start"`
	Stop  string `yaml:"stop"`
}

// DHCPStaticMapping defines a static DHCPv4 reservation.
type DHCPStaticMapping struct {
	Name string `yaml:"name"`
	IP   string `yaml:"ip"`
	MAC  string `yaml:"mac"`
}

// MDNSRepeaterConfig models mDNS repeater interfaces and IP version policy.
type MDNSRepeaterConfig struct {
	Interfaces  []string `yaml:"interfaces"`
	IPVersion   string   `yaml:"ip_version"`
	VRRPDisable bool     `yaml:"vrrp_disable"`
}

// NATConfig models nat.yaml (NAT64, NAT44, NAT66, and hardcoded DNS interception).
type NATConfig struct {
	NAT64Source []NAT64SourceRule `yaml:"nat64_source"`
	NAT44Source []NAT44SourceRule `yaml:"nat44_source"`
	NAT66Source []NAT66SourceRule `yaml:"nat66_source"`
	DNSRedirect DNSRedirectConfig `yaml:"dns_redirect"`
}

// NAT64SourceRule models a stateful NAT64 source translation rule.
type NAT64SourceRule struct {
	Rule               int    `yaml:"rule"`
	Description        string `yaml:"description"`
	SourcePrefix       string `yaml:"source_prefix"`
	PoolID             int    `yaml:"pool_id"`
	TranslationAddress string `yaml:"translation_address"`
	TranslationPort    string `yaml:"translation_port"`
}

// NAT44SourceRule models an IPv4 outbound NAT source rule.
type NAT44SourceRule struct {
	Rule               int    `yaml:"rule"`
	Description        string `yaml:"description"`
	OutboundInterface  string `yaml:"outbound_interface"`
	Protocol           string `yaml:"protocol"`
	SourceAddress      string `yaml:"source_address"`
	DestinationAddress string `yaml:"destination_address"`
	TranslationAddress string `yaml:"translation_address"`
	TranslationPort    string `yaml:"translation_port"`
}

// NAT66SourceRule models an IPv6 ULA outbound NAT source rule.
type NAT66SourceRule struct {
	Rule               int    `yaml:"rule"`
	Description        string `yaml:"description"`
	OutboundInterface  string `yaml:"outbound_interface"`
	SourcePrefix       string `yaml:"source_prefix"`
	DestinationPrefix  string `yaml:"destination_prefix"`
	TranslationAddress string `yaml:"translation_address"`
}

// DNSRedirectConfig models destination NAT redirection of hardcoded public DNS queries.
type DNSRedirectConfig struct {
	BaseRule           int    `yaml:"base_rule"`
	Step               int    `yaml:"step"`
	Selector           string `yaml:"selector"`
	Protocol           string `yaml:"protocol"`
	DestinationAddress string `yaml:"destination_address"`
	DestinationPort    int    `yaml:"destination_port"`
	TranslationAddress string `yaml:"translation_address"`
	TranslationPort    int    `yaml:"translation_port"`
}
