package firewall_test

import (
	"testing"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/firewall"
	"github.com/jackie/homelab/vyos/internal/render"
)

type policyCase struct {
	label    string
	packet   firewall.Packet
	expected string
}

func runPolicyCases(t *testing.T, casesForHost func(config.HostContext) []policyCase) {
	t.Helper()
	cfg, err := config.Load("../../config")
	if err != nil {
		t.Fatalf("config.Load: %v", err)
	}
	for _, hostName := range []string{"vyos-00", "vyos-01"} {
		t.Run(hostName, func(t *testing.T) {
			host, err := config.BuildHostContext(cfg, hostName, config.HostOptions{
				DummySecrets:   true,
				DummySSHPubKey: true,
			})
			if err != nil {
				t.Fatalf("BuildHostContext %s: %v", hostName, err)
			}
			compiled, err := firewall.Compile(cfg, host)
			if err != nil {
				t.Fatalf("firewall.Compile %s: %v", hostName, err)
			}
			renderedParsed, err := firewall.ParseVyOSLines(render.Firewall(compiled))
			if err != nil {
				t.Fatalf("firewall.ParseVyOSLines %s: %v", hostName, err)
			}
			simAST := firewall.NewSimulator(compiled)
			simRendered := firewall.NewSimulator(renderedParsed)

			for _, tc := range casesForHost(host) {
				t.Run(tc.label, func(t *testing.T) {
					decAST, err := simAST.Evaluate(tc.packet)
					if err != nil {
						t.Fatalf("AST evaluate error: %v", err)
					}
					decRendered, err := simRendered.Evaluate(tc.packet)
					if err != nil {
						t.Fatalf("Rendered evaluate error: %v", err)
					}
					if decAST.Action != tc.expected {
						t.Fatalf("got %s (rule %d: %s), expected %s", decAST.Action, decAST.RuleNumber, decAST.Description, tc.expected)
					}
					if decRendered.Action != decAST.Action {
						t.Fatalf("rendered round-trip mismatch: AST=%s rendered=%s", decAST.Action, decRendered.Action)
					}
				})
			}
		})
	}
}

func TestPreroutingPolicy(t *testing.T) {
	runPolicyCases(t, func(config.HostContext) []policyCase {
		return []policyCase{
			{
				label: "NAT64 RFC1918 embedding blocked before Jool",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					DestinationIP:    "64:ff9b::a00:1",
					DestinationPort:  443,
				},
				expected: "drop",
			},
			{
				label: "NAT64 direct port 53 from client VLAN blocked before Jool",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.2",
					Protocol:         "udp",
					DestinationIP:    "64:ff9b::101:101",
					DestinationPort:  53,
				},
				expected: "drop",
			},
			{
				label: "NAT64 global HTTPS allowed through raw prerouting",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					DestinationIP:    "64:ff9b::101:101",
					DestinationPort:  443,
				},
				expected: "accept",
			},
			{
				label: "Technitium NAT64 port 53 allowed through raw prerouting",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.53",
					Protocol:         "udp",
					DestinationIP:    "64:ff9b::101:101",
					DestinationPort:  53,
				},
				expected: "accept",
			},
		}
	})
}

func TestInputPolicy(t *testing.T) {
	runPolicyCases(t, func(host config.HostContext) []policyCase {
		return []policyCase{
			{
				label: "loopback accepted on input",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "lo",
					Protocol:         "tcp",
					DestinationPort:  179,
				},
				expected: "accept",
			},
			{
				label: "ICMPv6 accepted on input",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "ipv6-icmp",
				},
				expected: "accept",
			},
			{
				label: "Kea HA accepted only from peer to own management IP",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.99",
					Protocol:         "tcp",
					SourceIP:         host.HAPeerV4,
					DestinationIP:    host.ManagementV4,
					DestinationPort:  647,
				},
				expected: "accept",
			},
			{
				label: "Kea HA dropped from non-peer Primary LAN",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					SourceIP:         "10.0.2.50",
					DestinationIP:    host.ManagementV4,
					DestinationPort:  647,
				},
				expected: "drop",
			},
			{
				label: "conntrack-sync UDP accepted from peer to own management IP",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.99",
					Protocol:         "udp",
					SourceIP:         host.HAPeerV4,
					DestinationIP:    host.ManagementV4,
					DestinationPort:  3780,
				},
				expected: "accept",
			},
			{
				label: "conntrack-sync UDP dropped from non-peer Primary LAN",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "udp",
					SourceIP:         "10.0.2.50",
					DestinationIP:    host.ManagementV4,
					DestinationPort:  3780,
				},
				expected: "drop",
			},
			{
				label: "mDNS IPv4 accepted on mdns-if",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.4",
					Protocol:         "udp",
					DestinationPort:  5353,
				},
				expected: "accept",
			},
			{
				label: "mDNS IPv6 dropped on mdns-if",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.4",
					Protocol:         "udp",
					DestinationPort:  5353,
				},
				expected: "drop",
			},
			{
				label: "Incus control-plane GoBGP accepted from beelink-eq14-00 on eth0.99",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.99",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:1000::201",
					DestinationPort:  179,
				},
				expected: "accept",
			},
			{
				label: "Incus compute GoBGP accepted from hp-prodesk-600-00 on eth0.99",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.99",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:1000::203",
					DestinationPort:  179,
				},
				expected: "accept",
			},
			{
				label: "GoBGP dropped from rogue host on eth0.99",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.99",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:1000::250",
					DestinationPort:  179,
				},
				expected: "drop",
			},
			{
				label: "SSH from admin-if (wg0) accepted",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "wg0",
					Protocol:         "tcp",
					DestinationPort:  22,
				},
				expected: "accept",
			},
			{
				label: "SSH from Primary LAN to own IPv4 management IP accepted",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					DestinationIP:    host.ManagementV4,
					DestinationPort:  22,
				},
				expected: "accept",
			},
			{
				label: "SSH from Primary LAN to peer IPv4 management IP dropped on this node",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					DestinationIP:    host.HAPeerV4,
					DestinationPort:  22,
				},
				expected: "drop",
			},
			{
				label: "SSH from Primary LAN to own IPv6 management IP accepted",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.2",
					Protocol:         "tcp",
					DestinationIP:    host.ManagementV6,
					DestinationPort:  22,
				},
				expected: "accept",
			},
			{
				label: "SSH from Guest dropped",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth0.8",
					Protocol:         "tcp",
					DestinationIP:    host.ManagementV4,
					DestinationPort:  22,
				},
				expected: "drop",
			},
			{
				label: "SSH from WAN dropped",
				packet: firewall.Packet{
					Family:           "ipv4",
					Chain:            "input",
					InboundInterface: "eth1",
					Protocol:         "tcp",
					DestinationPort:  22,
				},
				expected: "drop",
			},
			{
				label: "WireGuard ports accepted on WAN",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth1",
					Protocol:         "udp",
					DestinationPort:  51821,
				},
				expected: "accept",
			},
			{
				label: "NTP accepted on onboarding eth0 IPv6",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0",
					Protocol:         "udp",
					DestinationPort:  123,
				},
				expected: "accept",
			},
			{
				label: "kube-platform worker allowed SSH to own IPv6 management IP via eth0.88",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.88",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:ca10::11",
					DestinationIP:    host.ManagementV6,
					DestinationPort:  22,
				},
				expected: "accept",
			},
			{
				label: "kube-home worker blocked from SSH to VyOS management IP via eth0.88",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "input",
					InboundInterface: "eth0.88",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:8900::11",
					DestinationIP:    host.ManagementV6,
					DestinationPort:  22,
				},
				expected: "drop",
			},
		}
	})
}

func TestOutputPolicy(t *testing.T) {
	runPolicyCases(t, func(config.HostContext) []policyCase {
		return []policyCase{
			{
				label: "IPv4 output defaults to accept",
				packet: firewall.Packet{
					Family:          "ipv4",
					Chain:           "output",
					DestinationIP:   "1.1.1.1",
					Protocol:        "tcp",
					DestinationPort: 443,
				},
				expected: "accept",
			},
		}
	})
}

func TestForwardPolicy(t *testing.T) {
	runPolicyCases(t, func(host config.HostContext) []policyCase {
		return []policyCase{
			{
				label: "untranslated NAT64 prefix blocked from WAN via ipv6-non-global",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth1",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:2000::50",
					DestinationIP:     "64:ff9b::101:101",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "admin-if allowed to forward anywhere",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.99",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					DestinationPort:   22,
				},
				expected: "accept",
			},
			{
				label: "onboarding allowed to Operations Center :8443",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					DestinationIP:     "fd0d:5283:9200:1000::254",
					DestinationPort:   8443,
				},
				expected: "accept",
			},
			{
				label: "onboarding blocked from WAN internet",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0",
					OutboundInterface: "eth1",
					Protocol:          "tcp",
					DestinationIP:     "2606:4700::1111",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "direct port 53 to WAN dropped for Primary LAN",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth1",
					Protocol:          "udp",
					SourceIP:          "10.0.2.50",
					DestinationIP:     "1.1.1.1",
					DestinationPort:   53,
				},
				expected: "drop",
			},
			{
				label: "Technitium allowed direct port 53 to WAN",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.53",
					OutboundInterface: "eth1",
					Protocol:          "udp",
					SourceIP:          "fd0d:5283:9200:5300::5",
					DestinationIP:     "2606:4700::1111",
					DestinationPort:   53,
				},
				expected: "accept",
			},
			{
				label: "Guest AirPlay TCP to IoT allowed",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.8",
					OutboundInterface: "eth0.4",
					Protocol:          "tcp",
					SourcePort:        40000,
					DestinationPort:   7000,
				},
				expected: "accept",
			},
			{
				label: "Guest SSH to IoT dropped",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.8",
					OutboundInterface: "eth0.4",
					Protocol:          "tcp",
					SourcePort:        40000,
					DestinationPort:   22,
				},
				expected: "drop",
			},
			{
				label: "Guest isolated from Primary LAN",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.8",
					OutboundInterface: "eth0.2",
					Protocol:          "tcp",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "IoT AirPlay UDP return to Guest allowed",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.4",
					OutboundInterface: "eth0.8",
					Protocol:          "udp",
					SourcePort:        45000,
					DestinationPort:   45000,
				},
				expected: "accept",
			},
			{
				label: "IoT HTTP to Primary dropped",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.4",
					OutboundInterface: "eth0.2",
					Protocol:          "tcp",
					DestinationPort:   80,
				},
				expected: "drop",
			},
			{
				label: "Omni on eth0.88 allowed to Incus cluster API on eth0.99",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:a000::80",
					DestinationIP:     "fd0d:5283:9200:1000::201",
					DestinationPort:   8443,
				},
				expected: "accept",
			},
			{
				label: "arbitrary eth0.88 host blocked from Incus API",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:a000::99",
					DestinationIP:     "fd0d:5283:9200:1000::201",
					DestinationPort:   8443,
				},
				expected: "drop",
			},
			{
				label: "kube-platform IAP node allowed to Operations Center :8443",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:ca10::41",
					DestinationIP:     "fd0d:5283:9200:1000::254",
					DestinationPort:   8443,
				},
				expected: "accept",
			},
			{
				label: "kube-platform IAP node blocked from Operations Center :443",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:ca10::41",
					DestinationIP:     "fd0d:5283:9200:1000::254",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "non-IAP kube-platform worker blocked from Operations Center :8443",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:ca10::11",
					DestinationIP:     "fd0d:5283:9200:1000::254",
					DestinationPort:   8443,
				},
				expected: "drop",
			},
			{
				label: "Primary LAN allowed HTTPS to CertMate on eth0.88",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					DestinationIP:     "fd0d:5283:9200:a000::24",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "Technitium DNS node allowed HTTPS to kube-platform internal gateway for Authentik OIDC",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.53",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:5300::5",
					DestinationIP:     "fd0d:5283:9200:ca00::10",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "Technitium DNS node blocked from non-443 port on kube-platform internal gateway",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.53",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:5300::5",
					DestinationIP:     "fd0d:5283:9200:ca00::10",
					DestinationPort:   80,
				},
				expected: "drop",
			},
			{
				label: "SDN transit <-> wg1 bidirectional forwarding accepted",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "wg1",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					DestinationPort:   6443,
				},
				expected: "accept",
			},
			{
				label: "unsolicited WAN ingress to internal LAN dropped",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth1",
					OutboundInterface: "eth0.2",
					Protocol:          "tcp",
					DestinationIP:     "fd0d:5283:9200:2000::50",
					DestinationPort:   22,
				},
				expected: "drop",
			},
			{
				label: "kube-home internal worker blocked from direct IPv6 internet egress",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth1",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::11",
					DestinationIP:     "2606:4700:4700::1111",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "kube-home internal worker blocked from Jool NAT64 prerouting",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.88",
					Protocol:         "tcp",
					SourceIP:         "fd0d:5283:9200:8900::11",
					DestinationIP:    "64:ff9b::101:101",
					DestinationPort:  443,
				},
				expected: "drop",
			},
			{
				label: "kube-home egress worker allowed HTTPS over IPv6 internet and NAT64",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth1",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::21",
					DestinationIP:     "2606:4700:4700::1111",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "kube-home egress worker allowed AirVPN UDP 1637 over NAT64",
				packet: firewall.Packet{
					Family:           "ipv6",
					Chain:            "prerouting",
					InboundInterface: "eth0.88",
					Protocol:         "udp",
					SourceIP:         "fd0d:5283:9200:8900::21",
					DestinationIP:    "64:ff9b::101:101",
					DestinationPort:  1637,
				},
				expected: "accept",
			},
			{
				label: "kube-home egress worker blocked on arbitrary TCP 80 internet egress",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth1",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::21",
					DestinationIP:     "2606:4700:4700::1111",
					DestinationPort:   80,
				},
				expected: "drop",
			},
			{
				label: "kube-home worker blocked from Incus hypervisor APIs on eth0.99",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::11",
					DestinationIP:     "fd0d:5283:9200:1000::203",
					DestinationPort:   8443,
				},
				expected: "drop",
			},
			{
				label: "kube-home worker blocked from External OpenBao VIP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::11",
					DestinationIP:     "fd0d:5283:9200:80::10",
					DestinationPort:   443,
				},
				expected: "drop",
			},
			{
				label: "kube-home worker allowed to kube-platform openbao-tenants VIP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::11",
					DestinationIP:     "fd0d:5283:9200:ca00::11",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "kube-platform worker allowed to kube-home auth gateway VIP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:ca10::11",
					DestinationIP:     "fd0d:5283:9200:8901::14",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN allowed HTTPS to kube-home gateway VIPs",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.88",
					Protocol:          "tcp",
					DestinationIP:     "fd0d:5283:9200:8901::10",
					DestinationPort:   443,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN allowed SSH to standby HA router IPv4 management IP",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "10.0.2.13",
					DestinationIP:     host.HAPeerV4,
					DestinationPort:   22,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN allowed SSH to standby HA router IPv6 management IP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:2000::13",
					DestinationIP:     host.HAPeerV6,
					DestinationPort:   22,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN allowed ICMPv4 to standby HA router management IP",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "icmp",
					SourceIP:          "10.0.2.13",
					DestinationIP:     host.HAPeerV4,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN allowed ICMPv6 to standby HA router management IP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "ipv6-icmp",
					SourceIP:          "fd0d:5283:9200:2000::13",
					DestinationIP:     host.HAPeerV6,
				},
				expected: "accept",
			},
			{
				label: "Primary LAN blocked from Kea HA port on standby HA router",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "10.0.2.13",
					DestinationIP:     host.HAPeerV4,
					DestinationPort:   647,
				},
				expected: "drop",
			},
			{
				label: "Primary LAN blocked from conntrack-sync port on standby HA router",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.2",
					OutboundInterface: "eth0.99",
					Protocol:          "udp",
					SourceIP:          "10.0.2.13",
					DestinationIP:     host.HAPeerV4,
					DestinationPort:   3780,
				},
				expected: "drop",
			},
			{
				label: "Guest VLAN blocked from SSH to standby HA router",
				packet: firewall.Packet{
					Family:            "ipv4",
					Chain:             "forward",
					InboundInterface:  "eth0.8",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "10.0.8.50",
					DestinationIP:     host.HAPeerV4,
					DestinationPort:   22,
				},
				expected: "drop",
			},
			{
				label: "kube-platform worker allowed SSH to standby HA router management IP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:ca10::11",
					DestinationIP:     host.HAPeerV6,
					DestinationPort:   22,
				},
				expected: "accept",
			},
			{
				label: "kube-home worker blocked from SSH to standby HA router management IP",
				packet: firewall.Packet{
					Family:            "ipv6",
					Chain:             "forward",
					InboundInterface:  "eth0.88",
					OutboundInterface: "eth0.99",
					Protocol:          "tcp",
					SourceIP:          "fd0d:5283:9200:8900::11",
					DestinationIP:     host.HAPeerV6,
					DestinationPort:   22,
				},
				expected: "drop",
			},
		}
	})
}
