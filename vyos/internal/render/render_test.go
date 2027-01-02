package render_test

import (
	"strings"
	"testing"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/render"
)

func TestHostRendersDifferOnlyOnNodeSpecificSettings(t *testing.T) {
	cfg, err := config.Load("../../config")
	if err != nil {
		t.Fatalf("config.Load: %v", err)
	}

	ctx00, err := config.BuildHostContext(cfg, "vyos-00", config.HostOptions{DummySecrets: true, DummySSHPubKey: true})
	if err != nil {
		t.Fatalf("BuildHostContext vyos-00: %v", err)
	}
	ctx01, err := config.BuildHostContext(cfg, "vyos-01", config.HostOptions{DummySecrets: true, DummySSHPubKey: true})
	if err != nil {
		t.Fatalf("BuildHostContext vyos-01: %v", err)
	}

	lines00, err := render.Section(cfg, ctx00, "all")
	if err != nil {
		t.Fatalf("render.Section vyos-00: %v", err)
	}
	lines01, err := render.Section(cfg, ctx01, "all")
	if err != nil {
		t.Fatalf("render.Section vyos-01: %v", err)
	}

	set00 := make(map[string]bool, len(lines00))
	for _, line := range lines00 {
		if !strings.HasPrefix(line, "set ") || strings.Contains(line, "@") || strings.Contains(line, "{{") {
			t.Fatalf("invalid rendered command for vyos-00: %q", line)
		}
		set00[line] = true
	}
	set01 := make(map[string]bool, len(lines01))
	for _, line := range lines01 {
		if !strings.HasPrefix(line, "set ") || strings.Contains(line, "@") || strings.Contains(line, "{{") {
			t.Fatalf("invalid rendered command for vyos-01: %q", line)
		}
		set01[line] = true
	}

	var only00, only01 []string
	for _, line := range lines00 {
		if !set01[line] {
			only00 = append(only00, line)
		}
	}
	for _, line := range lines01 {
		if !set00[line] {
			only01 = append(only01, line)
		}
	}
	if len(only00) == 0 || len(only00) != len(only01) {
		t.Fatalf("expected equal non-empty divergence sizes, got %d vs %d", len(only00), len(only01))
	}

	allowedPrefixes := []string{
		"set system host-name ",
		"set service ssh listen-address ",
		"set interfaces ethernet eth0 address ",
		"set interfaces ethernet eth0 vif ",
		"set service dhcp-server high-availability ",
		"set service conntrack-sync ",
		"set protocols bgp parameters router-id ",
		"set protocols static route ",
		"set protocols static route6 ",
		"set nat source rule 110 ",
		"set nat66 source rule 110 ",
		"set nat66 source rule 120 ",
		"set firewall group address-group primary-icmp-v4 ",
		"set firewall group ipv6-address-group primary-icmp-v6 ",
		"set firewall ipv4 input filter rule 70 ",
		"set firewall ipv4 input filter rule 80 ",
		"set firewall ipv4 input filter rule 160 ",
		"set firewall ipv6 input filter rule 160 ",
		"set firewall ipv6 input filter rule 190 ",
		"set firewall ipv4 forward filter rule 3170 ",
		"set firewall ipv6 forward filter rule 3170 ",
		"set firewall ipv6 forward filter rule 4190 ",
	}
	for _, line := range append(only00, only01...) {
		matched := false
		for _, prefix := range allowedPrefixes {
			if strings.HasPrefix(line, prefix) {
				matched = true
				break
			}
		}
		if !matched {
			t.Fatalf("unexpected host divergence: %q", line)
		}
	}
}
