// Package lint validates VyOS configuration schemas, firewall rules, and cross-section invariants.
package lint

import (
	"fmt"
	"net/netip"
	"strings"

	"github.com/google/shlex"
	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
	"github.com/jackie/homelab/vyos/internal/render"
)

// Lint runs schema, firewall, shadowing, cross-section, and rendered CLI checks.
func Lint(cfg *config.VyosConfig) []string {
	var errs []string
	checkNodes(cfg, &errs)
	if cfg.Nodes.Len() == 0 {
		return errs
	}

	validIfs := config.KnownInterfaces(cfg)
	vlanByID := checkSystemAndInterfaces(cfg, &errs)

	for _, hostName := range cfg.Nodes.Keys {
		host, err := config.BuildHostContext(cfg, hostName, config.HostOptions{
			DummySecrets:   true,
			DummySSHPubKey: true,
		})
		if err != nil {
			errs = append(errs, fmt.Sprintf("[%s] %v", hostName, err))
			continue
		}
		fw, err := firewall.Compile(cfg, host)
		if err != nil {
			errs = append(errs, fmt.Sprintf("[%s] %v", hostName, err))
			continue
		}
		nonFW, err := render.NonFirewall(cfg, host)
		if err != nil {
			errs = append(errs, fmt.Sprintf("[%s] %v", hostName, err))
			continue
		}
		secLines, err := render.Secrets(cfg, host)
		if err != nil {
			errs = append(errs, fmt.Sprintf("[%s] %v", hostName, err))
			continue
		}
		rendered := append(append(nonFW, render.Firewall(fw)...), secLines...)

		sim := firewall.NewSimulator(fw)
		checkFirewallDefaults(hostName, fw, &errs)
		checkFirewallGroups(hostName, fw, validIfs, &errs)
		checkRulesAndShadowing(cfg, hostName, fw, validIfs, &errs)
		checkMDNSConsistency(cfg, hostName, fw, sim, &errs)
		checkDHCPConsistency(cfg, hostName, fw, vlanByID, &errs)
		checkWireGuardAndRoutingAccess(cfg, hostName, sim, &errs)
		checkNAT64Guards(cfg, hostName, sim, &errs)
		checkConntrackSyncAccess(cfg, host, sim, validIfs, &errs)
		checkSSHAccess(cfg, host, sim, &errs)
		checkRenderedCLI(hostName, rendered, &errs)
	}
	return errs
}

func checkNodes(cfg *config.VyosConfig, errs *[]string) {
	if cfg.Nodes.Len() == 0 {
		*errs = append(*errs, "nodes.yaml: missing nodes entries")
		return
	}
	if cfg.Nodes.Len() != 2 {
		*errs = append(*errs, fmt.Sprintf("nodes.yaml: HA pair must have exactly 2 nodes, found %d", cfg.Nodes.Len()))
	}
	seenRoles := make(map[string]bool)
	for _, hostName := range cfg.Nodes.Keys {
		node := cfg.Nodes.Values[hostName]
		addr, err := netip.ParseAddr(node.ManagementIPv4)
		if err != nil || !addr.Is4() {
			*errs = append(*errs, fmt.Sprintf("nodes.yaml: %s invalid management_ipv4 %q", hostName, node.ManagementIPv4))
		}
		if node.KeaHARole != "primary" && node.KeaHARole != "secondary" {
			*errs = append(*errs, fmt.Sprintf("nodes.yaml: %s kea_ha_role must be 'primary' or 'secondary', got %q", hostName, node.KeaHARole))
			continue
		}
		if seenRoles[node.KeaHARole] {
			*errs = append(*errs, fmt.Sprintf("nodes.yaml: duplicate kea_ha_role %q", node.KeaHARole))
		}
		seenRoles[node.KeaHARole] = true
	}
	if cfg.Nodes.Len() == 2 && (!seenRoles["primary"] || !seenRoles["secondary"]) {
		*errs = append(*errs, "nodes.yaml: HA pair must include both 'primary' and 'secondary' kea_ha_role")
	}
}

func checkTrailingPeriod(text, context string, errs *[]string) {
	if text == "" || !strings.HasSuffix(text, ".") {
		*errs = append(*errs, fmt.Sprintf("%s: description must end with a trailing period: %q", context, text))
	}
}

func checkSystemAndInterfaces(cfg *config.VyosConfig, errs *[]string) map[int]config.VLANConfig {
	rollback := cfg.System.UpgradeFailureRollbackMinutes
	if rollback < 5 || rollback > 30 {
		*errs = append(*errs, fmt.Sprintf(
			"system.yaml: upgrade_failure_rollback_minutes must be between 5 and 30 (VyOS limit), got %d", rollback,
		))
	}
	checkTrailingPeriod(cfg.Interfaces.WAN.Description, "interfaces.wan", errs)
	checkTrailingPeriod(cfg.Interfaces.Onboarding.Description, "interfaces.onboarding", errs)

	vlanByID := make(map[int]config.VLANConfig, len(cfg.Interfaces.VLANs))
	for _, vlan := range cfg.Interfaces.VLANs {
		if _, dup := vlanByID[vlan.ID]; dup {
			*errs = append(*errs, fmt.Sprintf("interfaces.yaml: duplicate VLAN id %d", vlan.ID))
		}
		vlanByID[vlan.ID] = vlan
		checkTrailingPeriod(vlan.Description, fmt.Sprintf("interfaces.vlans[%d]", vlan.ID), errs)
	}
	return vlanByID
}

func checkRenderedCLI(hostName string, commands []string, errs *[]string) {
	for _, command := range commands {
		if !strings.HasPrefix(command, "set ") {
			*errs = append(*errs, fmt.Sprintf("[%s] non-set command rendered: %s", hostName, command))
		}
		if strings.Contains(command, "@") || strings.Contains(command, "{{") {
			*errs = append(*errs, fmt.Sprintf("[%s] unresolved placeholder in rendered command: %s", hostName, command))
		}
		tokens, err := shlex.Split(command)
		if err != nil {
			*errs = append(*errs, fmt.Sprintf("[%s] unparseable rendered command %q: %v", hostName, command, err))
			continue
		}
		for _, tok := range tokens {
			if tok == "None" || tok == "<nil>" {
				*errs = append(*errs, fmt.Sprintf("[%s] unresolved nil token in rendered command: %s", hostName, command))
			}
		}
	}
}
