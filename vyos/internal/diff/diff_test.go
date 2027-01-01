package diff_test

import (
	"slices"
	"strings"
	"testing"

	"github.com/google/shlex"
	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/diff"
	"github.com/jackie/homelab/vyos/internal/render"
)

func loadBaseRendered(t *testing.T) (*config.VyosConfig, config.HostContext, []string) {
	t.Helper()
	cfg, err := config.Load("../../config")
	if err != nil {
		t.Fatalf("config.Load: %v", err)
	}
	host, err := config.BuildHostContext(cfg, "vyos-00", config.HostOptions{DummySecrets: true, DummySSHPubKey: true})
	if err != nil {
		t.Fatalf("BuildHostContext: %v", err)
	}
	desired, err := render.Section(cfg, host, "base")
	if err != nil {
		t.Fatalf("render.Section: %v", err)
	}
	return cfg, host, desired
}

func TestDiffIdempotentWithUnquotedVyOSOutput(t *testing.T) {
	_, _, desired := loadBaseRendered(t)
	running := make([]string, 0, len(desired))
	for _, line := range desired {
		tokens, err := shlex.Split(line)
		if err != nil {
			t.Fatalf("shlex.Split(%q): %v", line, err)
		}
		if len(tokens) > 1 && !strings.Contains(tokens[len(tokens)-1], " ") {
			running = append(running, strings.ReplaceAll(line, "'", ""))
		} else {
			running = append(running, line)
		}
	}
	got, err := diff.Compute(running, desired, "base")
	if err != nil {
		t.Fatalf("diff.Compute: %v", err)
	}
	if len(got) != 0 {
		t.Fatalf("expected empty diff on unquoted running config, got %v", got)
	}
}

func TestDiffCollapsesDeletedFirewallRuleAndSwapsAttributes(t *testing.T) {
	_, _, desired := loadBaseRendered(t)
	running := make([]string, 0, len(desired)+6)
	for _, line := range desired {
		switch {
		case strings.HasPrefix(line, "set firewall ipv4 forward filter rule 3000 destination address "):
			running = append(running, "set firewall ipv4 forward filter rule 3000 destination group address-group 'mikrotik-v4'")
		case strings.HasPrefix(line, "set firewall ipv6 prerouting raw rule 10 "):
			// Swap live rule 10 onto an older rule that had inbound-interface + destination address.
			continue
		default:
			running = append(running, line)
		}
	}
	running = append(running,
		"set firewall ipv4 forward filter rule 120 action 'accept'",
		"set firewall ipv4 forward filter rule 120 description 'Old removed rule.'",
		"set firewall ipv4 forward filter rule 120 inbound-interface name 'eth0.2'",
		"set firewall ipv6 prerouting raw rule 10 action 'drop'",
		"set firewall ipv6 prerouting raw rule 10 description 'Block direct port 53 NAT64 egress from client VLANs before Jool PREROUTING.'",
		"set firewall ipv6 prerouting raw rule 10 inbound-interface group 'client-non-dns-egress-if'",
		"set firewall ipv6 prerouting raw rule 10 destination address '64:ff9b::/96'",
		"set firewall ipv6 prerouting raw rule 10 destination port '53'",
		"set firewall ipv6 prerouting raw rule 10 protocol 'tcp_udp'",
		"set firewall ipv6 prerouting raw rule 99 action 'drop'",
		"set firewall ipv6 prerouting raw rule 99 protocol 'tcp'",
	)

	diffLines, err := diff.Compute(running, desired, "base")
	if err != nil {
		t.Fatalf("diff.Compute: %v", err)
	}
	rule120Count := 0
	for _, line := range diffLines {
		if strings.Contains(line, "delete firewall ipv4 forward filter rule 120") {
			rule120Count++
		}
	}
	if rule120Count != 1 || !slices.Contains(diffLines, "delete firewall ipv4 forward filter rule 120") {
		t.Fatalf("expected collapsed rule 120 delete, got %v", diffLines)
	}
	if !slices.Contains(diffLines, "delete firewall ipv6 prerouting raw rule 99") {
		t.Fatalf("expected collapsed raw rule 99 delete, got %v", diffLines)
	}
	// Dropping all children under inbound-interface must delete the container so VyOS commit never sees an empty node.
	if !slices.Contains(diffLines, "delete firewall ipv6 prerouting raw rule 10 inbound-interface") {
		t.Fatalf("expected collapsed container delete for raw rule 10 inbound-interface, got %v", diffLines)
	}
	if slices.Contains(diffLines, "delete firewall ipv6 prerouting raw rule 10 inbound-interface group") {
		t.Fatalf("must not leave empty inbound-interface container on raw rule 10: %v", diffLines)
	}

	delIdx := slices.Index(diffLines, "delete firewall ipv4 forward filter rule 3000 destination group")
	setIdx := slices.Index(diffLines, "set firewall ipv4 forward filter rule 3000 destination address '10.0.1.254'")
	if delIdx < 0 || setIdx < 0 || delIdx >= setIdx {
		t.Fatalf("expected container delete before set replacement, got del=%d set=%d in %v", delIdx, setIdx, diffLines)
	}
}

func TestDiffPrunesStaleNonFirewallAndPreservesOSDefaults(t *testing.T) {
	_, _, desired := loadBaseRendered(t)
	preservedDefaults := []string{
		"set interfaces ethernet eth0 hw-id '52:54:00:11:22:33'",
		"set interfaces ethernet eth0 offload gro",
		"set interfaces ethernet eth1 mtu '1500'",
		"set interfaces loopback lo",
		"set service ssh client-keepalive-interval '180'",
		"set system config-management commit-revisions '100'",
		"set system conntrack modules ftp",
		"set system console device ttyS0 speed '115200'",
		"set system syslog global facility all level 'info'",
		"set system login operator-group operator command-policy allow '*'",
	}
	staleItems := []string{
		"set service ntp server time1.vyos.net",
		"set firewall group address-group mikrotik-v4 address '10.0.0.99'",
		"set interfaces ethernet eth0 vif 95 description 'Stale VLAN 95.'",
		"set interfaces ethernet eth0 vif 95 address '10.0.95.2/24'",
		"set high-availability vrrp group v4-stale vrid '95'",
		"set protocols bgp neighbor 10.0.53.99 remote-as '64853'",
		"set policy prefix-list stale-list rule 10 action 'permit'",
		"set nat source rule 96 outbound-interface name 'eth1'",
		"set service conntrack-sync ignore-address '192.0.2.99'",
		"set service router-advert interface eth0.95 prefix fd0d:5283:9200:9500::/64",
	}

	running := append(slices.Clone(desired), preservedDefaults...)
	running = append(running, staleItems...)
	diffLines, err := diff.Compute(running, desired, "base")
	if err != nil {
		t.Fatalf("diff.Compute: %v", err)
	}

	expectedDeletes := []string{
		"delete service ntp server 'time1.vyos.net'",
		"delete firewall group address-group mikrotik-v4 address '10.0.0.99'",
		"delete interfaces ethernet eth0 vif 95",
		"delete high-availability vrrp group v4-stale",
		"delete protocols bgp neighbor 10.0.53.99",
		"delete policy prefix-list stale-list",
		"delete nat source rule 96",
		"delete service conntrack-sync ignore-address '192.0.2.99'",
		"delete service router-advert interface eth0.95",
	}
	for _, exp := range expectedDeletes {
		if !slices.Contains(diffLines, exp) {
			t.Fatalf("missing expected delete %q in %v", exp, diffLines)
		}
	}

	preservedTokens := []string{
		"hw-id", "offload", "mtu", "loopback", "client-keepalive-interval",
		"console", "syslog", "operator-group", "config-management", "conntrack modules",
	}
	for _, line := range diffLines {
		for _, tok := range preservedTokens {
			if strings.Contains(line, tok) {
				t.Fatalf("preserved OS default unexpectedly modified: %q", line)
			}
		}
	}

	if slices.Index(diffLines, "delete protocols bgp neighbor 10.0.53.99") >= slices.Index(diffLines, "delete policy prefix-list stale-list") {
		t.Fatalf("BGP neighbor delete must precede prefix-list delete: %v", diffLines)
	}
	if slices.Index(diffLines, "delete high-availability vrrp group v4-stale") >= slices.Index(diffLines, "delete interfaces ethernet eth0 vif 95") {
		t.Fatalf("VRRP delete must precede VLAN vif delete: %v", diffLines)
	}
}

func TestDiffSecretsPrunesStaleWireGuardPeerAndRejectsBadSection(t *testing.T) {
	cfg, host, _ := loadBaseRendered(t)
	desiredSec, err := render.Section(cfg, host, "secrets")
	if err != nil {
		t.Fatalf("render.Section secrets: %v", err)
	}
	empty, err := diff.Compute(desiredSec, desiredSec, "secrets")
	if err != nil || len(empty) != 0 {
		t.Fatalf("expected idempotent secrets diff, got %v (err=%v)", empty, err)
	}

	runningSec := append(slices.Clone(desiredSec),
		"set interfaces wireguard wg1 peer old-worker public-key 'abc='",
		"set interfaces wireguard wg1 peer old-worker allowed-ips 'fd0d:5283:9200:3001::99/128'",
	)
	got, err := diff.Compute(runningSec, desiredSec, "secrets")
	if err != nil {
		t.Fatalf("diff.Compute stale wg peer: %v", err)
	}
	if !slices.Equal(got, []string{"delete interfaces wireguard wg1 peer old-worker"}) {
		t.Fatalf("unexpected stale wg peer diff: %v", got)
	}
	if _, err := diff.Compute(nil, nil, "invalid"); err == nil {
		t.Fatal("expected error for invalid section")
	}
}

func TestDiffPrunesMDNSVRRPDisable(t *testing.T) {
	_, _, desired := loadBaseRendered(t)
	running := append(slices.Clone(desired), "set service mdns repeater vrrp-disable")
	got, err := diff.Compute(running, desired, "base")
	if err != nil {
		t.Fatalf("diff.Compute: %v", err)
	}
	if !slices.Equal(got, []string{"delete service mdns repeater vrrp-disable"}) {
		t.Fatalf("unexpected mDNS vrrp-disable diff: %v", got)
	}
}
