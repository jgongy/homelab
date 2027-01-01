package config

import (
	"fmt"
	"strings"

	"gopkg.in/yaml.v3"
)

// VyosConfig is the top-level typed representation of the VyOS configuration directory.
type VyosConfig struct {
	Nodes      OrderedMap[NodeConfig]
	System     SystemConfig
	Interfaces InterfacesConfig
	Services   ServicesConfig
	NAT        NATConfig
	Routing    RoutingConfig
	WireGuard  WireGuardConfig
	Firewall   FirewallSourceConfig
}

// NodesFile models config/nodes.yaml.
type NodesFile struct {
	Nodes OrderedMap[NodeConfig] `yaml:"nodes"`
}

// NodeConfig models per-router management addressing and Kea HA role.
type NodeConfig struct {
	ManagementIPv4 string `yaml:"management_ipv4"`
	KeaHARole      string `yaml:"kea_ha_role"`
}

// HostContext holds resolved per-node addresses, HA peer metadata, SSH pubkey, and optional secrets.
type HostContext struct {
	HostName     string
	ManagementV4 string
	ManagementV6 string
	NodeOffset   string
	RouterID     string
	HAPeerName   string
	HAPeerV4     string
	HAPeerV6     string
	HAPeerOffset string
	KeaHARole    string
	SSHKeyType   string
	SSHKeyData   string
	Secrets      *SecretsConfig
}

// SecretsConfig holds decrypted WireGuard and Porkbun DDNS credentials.
type SecretsConfig struct {
	WireGuard map[string]WireGuardSecretSection
	Porkbun   *PorkbunSecret
}

// WireGuardSecretSection models keys and per-peer secrets for one WireGuard interface.
type WireGuardSecretSection struct {
	ServerPrivateKey string                         `yaml:"server_private_key"`
	ServerPublicKey  string                         `yaml:"server_public_key"`
	Peers            map[string]WireGuardPeerSecret `yaml:"peers"`
}

// WireGuardPeerSecret models public key, PSK, and optional endpoint for one WireGuard peer.
type WireGuardPeerSecret struct {
	PublicKey string `yaml:"public_key"`
	PSK       string `yaml:"psk"`
	Endpoint  string `yaml:"endpoint"`
}

// PorkbunSecret models dynamic DNS API credentials.
type PorkbunSecret struct {
	APIKey       string `yaml:"api_key"`
	SecretAPIKey string `yaml:"secret_api_key"`
}

// UnmarshalYAML strictly decodes vyos_wireguard_* and vyos_ddclient_porkbun secret blocks.
func (s *SecretsConfig) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == yaml.AliasNode && node.Alias != nil {
		node = node.Alias
	}
	s.WireGuard = make(map[string]WireGuardSecretSection)
	if node.Kind == yaml.ScalarNode && node.Tag == "!!null" {
		return nil
	}
	if node.Kind != yaml.MappingNode {
		return fmt.Errorf("expected secrets YAML mapping, got kind %d", node.Kind)
	}
	for index := 0; index+1 < len(node.Content); index += 2 {
		var key string
		if err := node.Content[index].Decode(&key); err != nil {
			return err
		}
		valNode := node.Content[index+1]
		switch {
		case key == "vyos_ddclient_porkbun":
			var porkbun PorkbunSecret
			if err := decodeStrictNode(valNode, &porkbun); err != nil {
				return fmt.Errorf("vyos_ddclient_porkbun: %w", err)
			}
			s.Porkbun = &porkbun
		case strings.HasPrefix(key, "vyos_wireguard_"):
			var wgSection WireGuardSecretSection
			if err := decodeStrictNode(valNode, &wgSection); err != nil {
				return fmt.Errorf("%s: %w", key, err)
			}
			s.WireGuard[key] = wgSection
		default:
			return fmt.Errorf("unexpected secret section %q", key)
		}
	}
	return nil
}
