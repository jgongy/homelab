package config

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"net/netip"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
)

const (
	// DummySSHKeyType and DummySSHKeyData avoid reading ~/.ssh during offline lint and tests.
	DummySSHKeyType = "ssh-ed25519"
	DummySSHKeyData = "AAAAC3NzaC1lZDI1NTE5AAAAIDummyTestKeyMaterialOnlyForOfflineValidation"
)

// HostOptions controls secrets and SSH key injection when resolving a HostContext.
type HostOptions struct {
	Secrets        *SecretsConfig
	DummySecrets   bool
	SSHPubKeyFile  string
	SSHPubKeyText  string
	DummySSHPubKey bool
}

func loadYAMLFile[T any](path string) (T, error) {
	var zero T
	raw, err := os.ReadFile(path)
	if err != nil {
		return zero, fmt.Errorf("reading %s: %w", path, err)
	}
	var docCheck yaml.Node
	docDecoder := yaml.NewDecoder(bytes.NewReader(raw))
	if err := docDecoder.Decode(&docCheck); err != nil {
		if errors.Is(err, io.EOF) {
			return zero, fmt.Errorf("empty configuration file: %s", path)
		}
		return zero, fmt.Errorf("decoding %s: %w", path, err)
	}
	if len(docCheck.Content) > 0 && docCheck.Content[0].Tag == "!!null" {
		return zero, fmt.Errorf("empty configuration file: %s", path)
	}
	parsed, err := DecodeStrictBytes[T](raw)
	if err != nil {
		return zero, fmt.Errorf("%s: %w", path, err)
	}
	return parsed, nil
}

// Load reads the explicit VyOS YAML config directory (no parent directory crawling).
func Load(configDir string) (*VyosConfig, error) {
	if configDir == "" {
		return nil, fmt.Errorf("config directory path is required")
	}
	firewallDir := filepath.Join(configDir, "firewall")
	forwardDir := filepath.Join(firewallDir, "forward")
	info, err := os.Stat(forwardDir)
	if err != nil || !info.IsDir() {
		return nil, fmt.Errorf("missing firewall forward directory: %s", forwardDir)
	}

	entries, err := os.ReadDir(forwardDir)
	if err != nil {
		return nil, fmt.Errorf("reading %s: %w", forwardDir, err)
	}
	var forwardNames []string
	for _, entry := range entries {
		if !entry.IsDir() && strings.HasSuffix(entry.Name(), ".yaml") {
			forwardNames = append(forwardNames, entry.Name())
		}
	}
	slices.Sort(forwardNames)

	forwardFiles := make([]ForwardPolicyFile, 0, len(forwardNames))
	for _, name := range forwardNames {
		loaded, err := loadYAMLFile[ForwardRulesFile](filepath.Join(forwardDir, name))
		if err != nil {
			return nil, err
		}
		forwardFiles = append(forwardFiles, ForwardPolicyFile{Filename: name, Rules: loaded.Rules})
	}

	nodesFile, err := loadYAMLFile[NodesFile](filepath.Join(configDir, "nodes.yaml"))
	if err != nil {
		return nil, err
	}
	systemCfg, err := loadYAMLFile[SystemConfig](filepath.Join(configDir, "system.yaml"))
	if err != nil {
		return nil, err
	}
	interfacesCfg, err := loadYAMLFile[InterfacesConfig](filepath.Join(configDir, "interfaces.yaml"))
	if err != nil {
		return nil, err
	}
	servicesCfg, err := loadYAMLFile[ServicesConfig](filepath.Join(configDir, "services.yaml"))
	if err != nil {
		return nil, err
	}
	natCfg, err := loadYAMLFile[NATConfig](filepath.Join(configDir, "nat.yaml"))
	if err != nil {
		return nil, err
	}
	routingCfg, err := loadYAMLFile[RoutingConfig](filepath.Join(configDir, "routing.yaml"))
	if err != nil {
		return nil, err
	}
	wgCfg, err := loadYAMLFile[WireGuardConfig](filepath.Join(configDir, "wireguard.yaml"))
	if err != nil {
		return nil, err
	}
	groupsFile, err := loadYAMLFile[FirewallGroupsFile](filepath.Join(firewallDir, "groups.yaml"))
	if err != nil {
		return nil, err
	}
	preroutingFile, err := loadYAMLFile[FirewallChainFile](filepath.Join(firewallDir, "prerouting.yaml"))
	if err != nil {
		return nil, err
	}
	inputFile, err := loadYAMLFile[FirewallChainFile](filepath.Join(firewallDir, "input.yaml"))
	if err != nil {
		return nil, err
	}
	outputFile, err := loadYAMLFile[FirewallChainFile](filepath.Join(firewallDir, "output.yaml"))
	if err != nil {
		return nil, err
	}

	return &VyosConfig{
		Nodes:      nodesFile.Nodes,
		System:     systemCfg,
		Interfaces: interfacesCfg,
		Services:   servicesCfg,
		NAT:        natCfg,
		Routing:    routingCfg,
		WireGuard:  wgCfg,
		Firewall: FirewallSourceConfig{
			Groups:     groupsFile,
			Prerouting: preroutingFile,
			Input:      inputFile,
			Output:     outputFile,
			Forward:    forwardFiles,
		},
	}, nil
}

// KnownInterfaces returns all loopback, trunk, WAN, dummy, VLAN, and WireGuard interface names.
func KnownInterfaces(cfg *VyosConfig) map[string]struct{} {
	result := map[string]struct{}{
		"lo":                            {},
		"eth0":                          {},
		cfg.Interfaces.WAN.Interface:    {},
		cfg.System.NAT64.DummyInterface: {},
	}
	for _, vlan := range cfg.Interfaces.VLANs {
		result[fmt.Sprintf("eth0.%d", vlan.ID)] = struct{}{}
	}
	for _, wgName := range cfg.WireGuard.Interfaces.Keys {
		result[wgName] = struct{}{}
	}
	return result
}

// BuildDummySecrets generates synthetic WireGuard and DDNS credentials for offline lint and tests.
func BuildDummySecrets(cfg *VyosConfig) *SecretsConfig {
	secrets := &SecretsConfig{
		WireGuard: make(map[string]WireGuardSecretSection, cfg.WireGuard.Interfaces.Len()),
		Porkbun: &PorkbunSecret{
			APIKey:       "pk1_dummy_api_key",
			SecretAPIKey: "sk1_dummy_secret_key",
		},
	}
	for wgIdx, wgName := range cfg.WireGuard.Interfaces.Keys {
		wgCfg := cfg.WireGuard.Interfaces.Values[wgName]
		peers := make(map[string]WireGuardPeerSecret, len(wgCfg.Peers))
		for peerIdx, peer := range wgCfg.Peers {
			entry := WireGuardPeerSecret{
				PublicKey: fmt.Sprintf("dummy-pubkey-%s-%s=", wgName, peer.SecretKey),
				PSK:       fmt.Sprintf("dummy-psk-%s-%s=", wgName, peer.SecretKey),
			}
			if peer.HasEndpoint {
				entry.Endpoint = fmt.Sprintf("198.51.100.%d", (wgIdx+1)*10+(peerIdx+1))
			}
			peers[peer.SecretKey] = entry
		}
		secrets.WireGuard[wgCfg.SecretSection] = WireGuardSecretSection{
			ServerPrivateKey: fmt.Sprintf("dummy-privkey-%s=", wgName),
			Peers:            peers,
		}
	}
	return secrets
}

// BuildHostContext resolves per-node IPs, HA peer details, SSH public key, and secrets.
func BuildHostContext(cfg *VyosConfig, hostName string, opts HostOptions) (HostContext, error) {
	nodeEntry, ok := cfg.Nodes.Get(hostName)
	if !ok {
		return HostContext{}, fmt.Errorf("unknown host %q; expected one of %v", hostName, cfg.Nodes.Keys)
	}
	var otherHosts []string
	for _, candidate := range cfg.Nodes.Keys {
		if candidate != hostName {
			otherHosts = append(otherHosts, candidate)
		}
	}
	if len(otherHosts) != 1 {
		return HostContext{}, fmt.Errorf("HA pair must have exactly 2 hosts, found %v", cfg.Nodes.Keys)
	}

	peerName := otherHosts[0]
	peerEntry := cfg.Nodes.Values[peerName]
	hostAddr, err := netip.ParseAddr(nodeEntry.ManagementIPv4)
	if err != nil || !hostAddr.Is4() {
		return HostContext{}, fmt.Errorf("host %q invalid IPv4 management address %q", hostName, nodeEntry.ManagementIPv4)
	}
	peerAddr, err := netip.ParseAddr(peerEntry.ManagementIPv4)
	if err != nil || !peerAddr.Is4() {
		return HostContext{}, fmt.Errorf("peer %q invalid IPv4 management address %q", peerName, peerEntry.ManagementIPv4)
	}
	nodeOffset := strconv.Itoa(int(hostAddr.As4()[3]))
	peerOffset := strconv.Itoa(int(peerAddr.As4()[3]))

	var mgmtVLAN *VLANConfig
	for i := range cfg.Interfaces.VLANs {
		if cfg.Interfaces.VLANs[i].ID == 99 {
			mgmtVLAN = &cfg.Interfaces.VLANs[i]
			break
		}
	}
	if mgmtVLAN == nil {
		return HostContext{}, fmt.Errorf("required VLAN 99 not found in interfaces.yaml")
	}
	mgmtV6Prefix, err := SplitIPv6Prefix(mgmtVLAN.IPv6CIDR, "VLAN 99")
	if err != nil {
		return HostContext{}, err
	}

	keyType, keyData, err := loadSSHPublicKey(cfg, opts)
	if err != nil {
		return HostContext{}, err
	}

	resolvedSecrets := &SecretsConfig{WireGuard: map[string]WireGuardSecretSection{}}
	if opts.DummySecrets {
		resolvedSecrets = BuildDummySecrets(cfg)
	} else if opts.Secrets != nil {
		resolvedSecrets = opts.Secrets
	}

	return HostContext{
		HostName:     hostName,
		ManagementV4: nodeEntry.ManagementIPv4,
		ManagementV6: fmt.Sprintf("%s::%s", mgmtV6Prefix, nodeOffset),
		NodeOffset:   nodeOffset,
		RouterID:     nodeEntry.ManagementIPv4,
		HAPeerName:   peerName,
		HAPeerV4:     peerEntry.ManagementIPv4,
		HAPeerV6:     fmt.Sprintf("%s::%s", mgmtV6Prefix, peerOffset),
		HAPeerOffset: peerOffset,
		KeaHARole:    nodeEntry.KeaHARole,
		SSHKeyType:   keyType,
		SSHKeyData:   keyData,
		Secrets:      resolvedSecrets,
	}, nil
}

func loadSSHPublicKey(cfg *VyosConfig, opts HostOptions) (string, string, error) {
	if opts.DummySSHPubKey {
		return DummySSHKeyType, DummySSHKeyData, nil
	}
	text := opts.SSHPubKeyText
	if text == "" {
		keyPath := opts.SSHPubKeyFile
		if keyPath == "" {
			var err error
			keyPath, err = ExpandUserPath(cfg.System.SSH.PublicKeyFile)
			if err != nil {
				return "", "", err
			}
		}
		raw, err := os.ReadFile(keyPath)
		if err != nil {
			return "", "", fmt.Errorf("SSH public key file not found (%s): %w", keyPath, err)
		}
		text = string(raw)
	}
	parts := strings.Fields(strings.TrimSpace(text))
	if len(parts) < 2 {
		return "", "", fmt.Errorf("invalid SSH public key format (expected '<type> <base64>')")
	}
	return parts[0], parts[1], nil
}

// ExpandUserPath expands a leading '~/' against the current user's home directory.
func ExpandUserPath(path string) (string, error) {
	if path == "~" {
		return os.UserHomeDir()
	}
	if strings.HasPrefix(path, "~/") {
		home, err := os.UserHomeDir()
		if err != nil {
			return "", err
		}
		return filepath.Join(home, path[2:]), nil
	}
	return path, nil
}
