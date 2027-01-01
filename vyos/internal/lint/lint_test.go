package lint_test

import (
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/lint"
)

func strPtr(s string) *string { return &s }

func loadTestConfig(t *testing.T) *config.VyosConfig {
	t.Helper()
	cfg, err := config.Load("../../config")
	if err != nil {
		t.Fatalf("config.Load: %v", err)
	}
	return cfg
}

func assertLintErrorContains(t *testing.T, errs []string, substr string) {
	t.Helper()
	for _, e := range errs {
		if strings.Contains(e, substr) {
			return
		}
	}
	t.Fatalf("expected lint error containing %q, got %v", substr, errs)
}

func TestLintPassesCleanly(t *testing.T) {
	cfg := loadTestConfig(t)
	if errs := lint.Lint(cfg); len(errs) != 0 {
		t.Fatalf("expected zero lint errors, got: %v", errs)
	}
}

func TestStrictYAMLRejectsUnknownFields(t *testing.T) {
	badRule := []byte("action: accept\nfamilies: [ipv4]\ndescription: Unknown key.\nin_if: eth0.2\n")
	if _, err := config.DecodeStrictBytes[config.RuleSpec](badRule); err == nil {
		t.Fatal("expected DecodeStrictBytes to reject unknown RuleSpec field 'in_if'")
	}
	badNode := []byte("nodes:\n  vyos-00:\n    management_ipv4: 10.0.0.2\n    kea_ha_role: primary\n    extra_field: oops\n")
	if _, err := config.DecodeStrictBytes[config.NodesFile](badNode); err == nil {
		t.Fatal("expected DecodeStrictBytes to reject unknown NodeConfig field 'extra_field'")
	}
	validSecret := []byte("vyos_wireguard_road_warrior:\n  server_private_key: priv=\n  server_public_key: pub=\n  peers: {}\n")
	if _, err := config.DecodeStrictBytes[config.SecretsConfig](validSecret); err != nil {
		t.Fatalf("expected DecodeStrictBytes to accept server_public_key: %v", err)
	}
	badSecret := []byte("vyos_wireguard_road_warrior:\n  server_private_key: priv=\n  unexpected_field: x\n  peers: {}\n")
	if _, err := config.DecodeStrictBytes[config.SecretsConfig](badSecret); err == nil {
		t.Fatal("expected DecodeStrictBytes to reject unknown WireGuardSecretSection field")
	}
}

func TestNegativeLintRollbackBelowVyOSMinimum(t *testing.T) {
	cfg := loadTestConfig(t)
	cfg.System.UpgradeFailureRollbackMinutes = 1
	assertLintErrorContains(t, lint.Lint(cfg), "between 5 and 30")
}

func TestNegativeLintMissingTrailingPeriod(t *testing.T) {
	cfg := loadTestConfig(t)
	cfg.Firewall.Input.Rules[0].Description = config.FamilyString{Scalar: strPtr("Missing period")}
	assertLintErrorContains(t, lint.Lint(cfg), "trailing period")
}

func TestNegativeLintUnknownFirewallGroup(t *testing.T) {
	cfg := loadTestConfig(t)
	cfg.Firewall.Prerouting.Rules[0].DestinationGroup = config.FamilyString{Scalar: strPtr("nonexistent-group")}
	assertLintErrorContains(t, lint.Lint(cfg), "unknown ipv6 firewall group")
}

func TestNegativeLintAddressFamilyAndICMPPortChecks(t *testing.T) {
	cfgICMP := loadTestConfig(t)
	cfgICMP.Firewall.Forward[0].Rules = append(cfgICMP.Firewall.Forward[0].Rules, config.RuleSpec{
		Action:      "accept",
		Families:    []string{"ipv6"},
		Description: config.FamilyString{Scalar: strPtr("Wrong icmp protocol on ipv6.")},
		Protocol:    config.FamilyString{Scalar: strPtr("icmp")},
	})
	assertLintErrorContains(t, lint.Lint(cfgICMP), "ipv6-icmp")

	cfgPort := loadTestConfig(t)
	cfgPort.Firewall.Forward[0].Rules = append(cfgPort.Firewall.Forward[0].Rules, config.RuleSpec{
		Action:          "accept",
		Families:        []string{"ipv4"},
		Description:     config.FamilyString{Scalar: strPtr("Port on ICMP rule.")},
		Protocol:        config.FamilyString{Scalar: strPtr("icmp")},
		DestinationPort: config.PortSpec{Value: strPtr("80")},
	})
	assertLintErrorContains(t, lint.Lint(cfgPort), "ports require tcp/udp/tcp_udp protocol")
}

func TestNegativeLintUnusedGroupAndShadowing(t *testing.T) {
	cfgUnused := loadTestConfig(t)
	cfgUnused.Firewall.Groups.AddressGroups.Set("unused-test", config.AddressGroupSpec{
		IPv4: &config.AddressGroupFamily{
			Description: "Unused test group.",
			Members:     []string{"10.0.0.250"},
		},
	})
	assertLintErrorContains(t, lint.Lint(cfgUnused), `unused firewall address-group "unused-test-v4"`)

	cfgShadow := loadTestConfig(t)
	cfgShadow.Firewall.Forward[2].Rules = append(cfgShadow.Firewall.Forward[2].Rules, config.RuleSpec{
		Action:            "accept",
		Families:          []string{"ipv4"},
		Description:       config.FamilyString{Scalar: strPtr("Shadowed Primary to IoT HTTP rule.")},
		InboundInterface:  strPtr("eth0.2"),
		OutboundInterface: strPtr("eth0.4"),
		Protocol:          config.FamilyString{Scalar: strPtr("tcp")},
		DestinationPort:   config.PortSpec{Value: strPtr("80")},
	})
	assertLintErrorContains(t, lint.Lint(cfgShadow), "shadowed by earlier rule")

	// Verify negated IP group complement stays restricted to IPv4 so !hypervisors subsumes 10.0.2.50.
	cfgNegShadow := loadTestConfig(t)
	cfgNegShadow.Firewall.Forward[2].Rules = append(cfgNegShadow.Firewall.Forward[2].Rules,
		config.RuleSpec{
			Action:            "accept",
			Families:          []string{"ipv4"},
			Description:       config.FamilyString{Scalar: strPtr("Allow non-hypervisor sources on eth0.8.")},
			InboundInterface:  strPtr("eth0.8"),
			OutboundInterface: strPtr("eth0.88"),
			SourceGroup:       config.FamilyString{Scalar: strPtr("!hypervisors")},
			Protocol:          config.FamilyString{Scalar: strPtr("tcp")},
			DestinationPort:   config.PortSpec{Value: strPtr("443")},
		},
		config.RuleSpec{
			Action:            "accept",
			Families:          []string{"ipv4"},
			Description:       config.FamilyString{Scalar: strPtr("Shadowed non-hypervisor client rule.")},
			InboundInterface:  strPtr("eth0.8"),
			OutboundInterface: strPtr("eth0.88"),
			Source:            config.FamilyString{Scalar: strPtr("10.0.2.50")},
			Protocol:          config.FamilyString{Scalar: strPtr("tcp")},
			DestinationPort:   config.PortSpec{Value: strPtr("443")},
		},
	)
	assertLintErrorContains(t, lint.Lint(cfgNegShadow), "Allow non-hypervisor sources on eth0.8.")

	// Verify an IP inside hypervisors (10.0.1.201) is NOT shadowed by !hypervisors.
	cfgNotShadowed := loadTestConfig(t)
	cfgNotShadowed.Firewall.Forward[2].Rules = append(cfgNotShadowed.Firewall.Forward[2].Rules,
		config.RuleSpec{
			Action:            "accept",
			Families:          []string{"ipv4"},
			Description:       config.FamilyString{Scalar: strPtr("Allow non-hypervisor sources on eth0.8.")},
			InboundInterface:  strPtr("eth0.8"),
			OutboundInterface: strPtr("eth0.88"),
			SourceGroup:       config.FamilyString{Scalar: strPtr("!hypervisors")},
			Protocol:          config.FamilyString{Scalar: strPtr("tcp")},
			DestinationPort:   config.PortSpec{Value: strPtr("443")},
		},
		config.RuleSpec{
			Action:            "accept",
			Families:          []string{"ipv4"},
			Description:       config.FamilyString{Scalar: strPtr("Allow single hypervisor IP on eth0.8.")},
			InboundInterface:  strPtr("eth0.8"),
			OutboundInterface: strPtr("eth0.88"),
			Source:            config.FamilyString{Scalar: strPtr("10.0.1.201")},
			Protocol:          config.FamilyString{Scalar: strPtr("tcp")},
			DestinationPort:   config.PortSpec{Value: strPtr("443")},
		},
	)
	if errs := lint.Lint(cfgNotShadowed); len(errs) != 0 {
		t.Fatalf("expected no shadowing for hypervisor IP against !hypervisors, got %v", errs)
	}
}

func TestNegativeLintDuplicateForwardBandAndOverflow(t *testing.T) {
	cfgDup := loadTestConfig(t)
	cfgDup.Firewall.Forward = append(cfgDup.Firewall.Forward, config.ForwardPolicyFile{
		Filename: "10-duplicate.yaml",
	})
	assertLintErrorContains(t, lint.Lint(cfgDup), "duplicate forward band prefix 10")

	cfgOverflow := loadTestConfig(t)
	for i := range 100 {
		cfgOverflow.Firewall.Forward[0].Rules = append(cfgOverflow.Firewall.Forward[0].Rules, config.RuleSpec{
			Action:           "accept",
			Families:         []string{"ipv4"},
			Description:      config.FamilyString{Scalar: strPtr(fmt.Sprintf("Dummy overflow rule %d.", i))},
			InboundInterface: strPtr("lo"),
			Destination:      config.FamilyString{Scalar: strPtr(fmt.Sprintf("192.0.2.%d", (i%250)+1))},
		})
	}
	assertLintErrorContains(t, lint.Lint(cfgOverflow), "overflows band limit")
}

func TestNegativeLintCrossSectionInvariants(t *testing.T) {
	cfgMDNS := loadTestConfig(t)
	cfgMDNS.Services.MDNSRepeater.IPVersion = "ipv6"
	assertLintErrorContains(t, lint.Lint(cfgMDNS), "mDNS IPv6 mismatch")

	cfgMDNSIfs := loadTestConfig(t)
	cfgMDNSIfs.Services.MDNSRepeater.Interfaces = append(cfgMDNSIfs.Services.MDNSRepeater.Interfaces, "eth0.53")
	assertLintErrorContains(t, lint.Lint(cfgMDNSIfs), "mdns-if")

	cfgWG := loadTestConfig(t)
	wg0 := cfgWG.WireGuard.Interfaces.Values["wg0"]
	wg0.Port = 51999
	cfgWG.WireGuard.Interfaces.Set("wg0", wg0)
	assertLintErrorContains(t, lint.Lint(cfgWG), "WireGuard wg0 port 51999 blocked")

	cfgBGP := loadTestConfig(t)
	var withoutBGP []config.RuleSpec
	for _, r := range cfgBGP.Firewall.Input.Rules {
		if r.DestinationPort.Value != nil && *r.DestinationPort.Value == "179" {
			continue
		}
		withoutBGP = append(withoutBGP, r)
	}
	cfgBGP.Firewall.Input.Rules = withoutBGP
	assertLintErrorContains(t, lint.Lint(cfgBGP), "blocked on TCP 179")

	cfgNAT64 := loadTestConfig(t)
	cfgNAT64.Firewall.Prerouting.Rules = cfgNAT64.Firewall.Prerouting.Rules[1:]
	assertLintErrorContains(t, lint.Lint(cfgNAT64), "NAT64 guard failed (ipv6 prerouting RFC1918 NAT64 embedding drop")

	cfgConntrack := loadTestConfig(t)
	var withoutCT []config.RuleSpec
	for _, r := range cfgConntrack.Firewall.Input.Rules {
		if r.DestinationPort.Value != nil && *r.DestinationPort.Value == "3780" {
			continue
		}
		withoutCT = append(withoutCT, r)
	}
	cfgConntrack.Firewall.Input.Rules = withoutCT
	assertLintErrorContains(t, lint.Lint(cfgConntrack), "conntrack-sync UDP 3780")

	cfgV6NG := loadTestConfig(t)
	ng := cfgV6NG.Firewall.Groups.IPv6NetworkGroups.Values["ipv6-non-global"]
	ng.Networks = slices.DeleteFunc(slices.Clone(ng.Networks), func(s string) bool { return s == "64:ff9b::/96" })
	cfgV6NG.Firewall.Groups.IPv6NetworkGroups.Set("ipv6-non-global", ng)
	assertLintErrorContains(t, lint.Lint(cfgV6NG), "untranslated NAT64")

	cfgNodes := loadTestConfig(t)
	n01 := cfgNodes.Nodes.Values["vyos-01"]
	n01.KeaHARole = "primary"
	cfgNodes.Nodes.Set("vyos-01", n01)
	assertLintErrorContains(t, lint.Lint(cfgNodes), "duplicate kea_ha_role")
}
