package exporter

import (
	"slices"
	"strings"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/diff"
)

// NormalizeForHAParity rewrites known node-identity tokens in canonical base-section
// paths so two VyOS HA peers with identical shared configuration normalize to equal sets,
// even if both nodes lag behind Git or differ in rule numbering.
func NormalizeForHAParity(host config.HostContext, lines []string) ([]string, error) {
	canonical, err := diff.CanonicalBaseLines(lines)
	if err != nil {
		return nil, err
	}

	selfV4Slash := "." + host.NodeOffset + "/"
	selfV6Suffix := "::" + host.NodeOffset
	peerV6Suffix := "::" + host.HAPeerOffset

	out := make([]string, 0, len(canonical))
	for _, entry := range canonical {
		tokens := strings.Split(entry, "\x00")
		// Conntrack-sync ignore-address lists all local and peer interface IPs symmetrically;
		// replace both offsets with a shared tag so the sorted sets compare identically.
		if len(tokens) == 4 && tokens[0] == "service" && tokens[1] == "conntrack-sync" && tokens[2] == "ignore-address" {
			v := tokens[3]
			switch {
			case strings.HasSuffix(v, "."+host.NodeOffset):
				tokens[3] = strings.TrimSuffix(v, "."+host.NodeOffset) + ".<node>"
			case strings.HasSuffix(v, "."+host.HAPeerOffset):
				tokens[3] = strings.TrimSuffix(v, "."+host.HAPeerOffset) + ".<node>"
			case strings.HasSuffix(v, selfV6Suffix):
				tokens[3] = strings.TrimSuffix(v, selfV6Suffix) + "::<node>"
			case strings.HasSuffix(v, peerV6Suffix):
				tokens[3] = strings.TrimSuffix(v, peerV6Suffix) + "::<node>"
			}
			out = append(out, strings.Join(tokens, "\x00"))
			continue
		}

		for i, tok := range tokens {
			switch {
			case tok == host.HostName:
				tokens[i] = "<self_host>"
			case tok == host.HAPeerName:
				tokens[i] = "<peer_host>"
			case tok == host.ManagementV4:
				tokens[i] = "<self_v4>"
			case tok == host.HAPeerV4:
				tokens[i] = "<peer_v4>"
			case tok == host.ManagementV6:
				tokens[i] = "<self_v6>"
			case tok == host.HAPeerV6:
				tokens[i] = "<peer_v6>"
			case tok == host.ManagementV6+"/128":
				tokens[i] = "<self_v6>/128"
			case tok == host.HAPeerV6+"/128":
				tokens[i] = "<peer_v6>/128"
			case i == len(tokens)-1 && len(tokens) >= 4 && tokens[0] == "service" && tokens[1] == "dhcp-server" && tokens[2] == "high-availability" && tokens[3] == "status" && tok == host.KeaHARole:
				tokens[i] = "<kea_role>"
			case strings.Contains(tok, selfV4Slash):
				tokens[i] = strings.Replace(tok, selfV4Slash, ".<self>/", 1)
			case strings.HasSuffix(tok, selfV6Suffix+"/64"):
				tokens[i] = strings.TrimSuffix(tok, selfV6Suffix+"/64") + "::<self>/64"
			}
		}
		out = append(out, strings.Join(tokens, "\x00"))
	}
	slices.Sort(out)
	return out, nil
}

// HAConfigsInSync reports whether two HA peers have identical normalized base configuration.
func HAConfigsInSync(hostA, hostB config.HostContext, linesA, linesB []string) (bool, error) {
	normA, err := NormalizeForHAParity(hostA, linesA)
	if err != nil {
		return false, err
	}
	normB, err := NormalizeForHAParity(hostB, linesB)
	if err != nil {
		return false, err
	}
	return slices.Equal(normA, normB), nil
}
