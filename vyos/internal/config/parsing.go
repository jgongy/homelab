package config

import (
	"fmt"
	"net/netip"
	"slices"
	"strconv"
	"strings"
)

// PortRange represents an inclusive TCP/UDP port interval [Low, High].
type PortRange struct {
	Low  int
	High int
}

// SplitIPv6Prefix validates a strict /64 IPv6 CIDR while keeping raw zero padding.
func SplitIPv6Prefix(ipv6CIDR, context string) (string, error) {
	if !strings.Contains(ipv6CIDR, "::/") {
		return "", fmt.Errorf("%s: expected IPv6 '::/64' CIDR, got %q", context, ipv6CIDR)
	}
	prefix, err := netip.ParsePrefix(ipv6CIDR)
	if err != nil {
		return "", fmt.Errorf("%s: invalid IPv6 CIDR %q: %w", context, ipv6CIDR, err)
	}
	if !prefix.Addr().Is6() || prefix != prefix.Masked() || prefix.Bits() != 64 {
		return "", fmt.Errorf("%s: expected strict /64 prefix, got %q", context, ipv6CIDR)
	}
	rawPrefix, _, _ := strings.Cut(ipv6CIDR, "::/")
	return rawPrefix, nil
}

// SplitIPv4Subnet validates a strict /23 or /24 IPv4 CIDR and returns (first_three_octets, bits).
func SplitIPv4Subnet(ipv4CIDR, context string) (string, int, error) {
	prefix, err := netip.ParsePrefix(ipv4CIDR)
	if err != nil {
		return "", 0, fmt.Errorf("%s: invalid IPv4 CIDR %q: %w", context, ipv4CIDR, err)
	}
	if !prefix.Addr().Is4() || prefix != prefix.Masked() || (prefix.Bits() != 23 && prefix.Bits() != 24) {
		return "", 0, fmt.Errorf("%s: expected strict /23 or /24 IPv4 prefix, got %q", context, ipv4CIDR)
	}
	octets := prefix.Addr().As4()
	return fmt.Sprintf("%d.%d.%d", octets[0], octets[1], octets[2]), prefix.Bits(), nil
}

// ResolveReference resolves '@hosts.*', '@prefixes.*', '@nat64.*', and '@node.*' placeholders.
func ResolveReference(value string, cfg *VyosConfig, host HostContext) (string, error) {
	if !strings.HasPrefix(value, "@") {
		return value, nil
	}
	baseRef, maskPart, hasMask := strings.Cut(value, "/")
	prefixSuffix := ""
	if hasMask {
		prefixSuffix = "/" + maskPart
	}

	namespace, key, hasDot := strings.Cut(baseRef[1:], ".")
	if !hasDot || key == "" {
		return "", fmt.Errorf("invalid reference syntax %q", value)
	}

	var resolved string
	var ok bool
	switch namespace {
	case "hosts":
		resolved, ok = cfg.System.Hosts.Get(key)
	case "prefixes":
		resolved, ok = cfg.System.Prefixes.Get(key)
	case "nat64":
		resolved, ok = resolveNAT64Key(cfg.System.NAT64, key)
	case "node":
		resolved, ok = resolveNodeKey(host, key)
	default:
		return "", fmt.Errorf("unknown reference namespace in %q", value)
	}
	if !ok {
		return "", fmt.Errorf("unknown key %q in reference %q", key, value)
	}
	if prefixSuffix != "" && strings.Contains(resolved, "/") {
		return "", fmt.Errorf("cannot append %q to CIDR reference %q (%s)", prefixSuffix, value, resolved)
	}
	return resolved + prefixSuffix, nil
}

func resolveNAT64Key(nat64 NAT64Config, key string) (string, bool) {
	switch key {
	case "ipv4_pool_address":
		return nat64.IPv4PoolAddress, true
	case "ipv4_pool_cidr":
		return nat64.IPv4PoolAddress + "/32", true
	case "ipv4_pool_port_range":
		return nat64.IPv4PoolPortRange, true
	case "ipv6_prefix":
		return nat64.IPv6Prefix, true
	default:
		return "", false
	}
}

func resolveNodeKey(host HostContext, key string) (string, bool) {
	switch key {
	case "management_v4":
		return host.ManagementV4, true
	case "management_v6":
		return host.ManagementV6, true
	case "ha_peer_v4":
		return host.HAPeerV4, true
	case "ha_peer_v6":
		return host.HAPeerV6, true
	case "ha_peer_offset":
		return host.HAPeerOffset, true
	case "ha_peer_name":
		return host.HAPeerName, true
	case "router_id":
		return host.RouterID, true
	case "offset":
		return host.NodeOffset, true
	default:
		return "", false
	}
}

// ExpandIPRange resolves references and expands decimal '..' IP ranges (e.g., '10.0.1.201..206').
func ExpandIPRange(memberSpec string, cfg *VyosConfig, host HostContext) ([]string, error) {
	resolved, err := ResolveReference(memberSpec, cfg, host)
	if err != nil {
		return nil, err
	}
	startAddr, endSuffix, isRange := strings.Cut(resolved, "..")
	if !isRange {
		if _, err := netip.ParseAddr(resolved); err != nil {
			return nil, fmt.Errorf("%q: invalid IP address %q: %w", memberSpec, resolved, err)
		}
		return []string{resolved}, nil
	}
	endNum, err := parseUnsignedDecimal(endSuffix)
	if err != nil {
		return nil, fmt.Errorf("range end must be a decimal integer in %q", memberSpec)
	}
	sep := ":"
	if strings.Contains(startAddr, ".") {
		sep = "."
	}
	lastSep := strings.LastIndex(startAddr, sep)
	if lastSep < 0 {
		return nil, fmt.Errorf("invalid range address %q", memberSpec)
	}
	addrPrefix, startSuffix := startAddr[:lastSep], startAddr[lastSep+1:]
	startNum, err := parseUnsignedDecimal(startSuffix)
	if err != nil {
		return nil, fmt.Errorf("range start suffix must be decimal in %q", memberSpec)
	}
	if endNum < startNum {
		return nil, fmt.Errorf("descending IP range in %q", memberSpec)
	}

	expanded := make([]string, 0, endNum-startNum+1)
	for num := startNum; num <= endNum; num++ {
		candidate := fmt.Sprintf("%s%s%d", addrPrefix, sep, num)
		if _, err := netip.ParseAddr(candidate); err != nil {
			return nil, fmt.Errorf("%q generated invalid IP %q: %w", memberSpec, candidate, err)
		}
		expanded = append(expanded, candidate)
	}
	return expanded, nil
}

// ParsePortRanges parses comma-separated ports or ranges into sorted, merged PortRange slices.
func ParsePortRanges(portSpec *string, context string) ([]PortRange, error) {
	if portSpec == nil {
		return nil, nil
	}
	rawTokens := strings.Split(*portSpec, ",")
	intervals := make([]PortRange, 0, len(rawTokens))
	for _, rawToken := range rawTokens {
		token := strings.TrimSpace(rawToken)
		if token == "" {
			return nil, fmt.Errorf("%s: empty port token in %q", context, *portSpec)
		}
		if lowStr, highStr, isRange := strings.Cut(token, "-"); isRange {
			low, errLow := parseUnsignedDecimal(lowStr)
			high, errHigh := parseUnsignedDecimal(highStr)
			if errLow != nil || errHigh != nil || low < 1 || high > 65535 || low > high {
				return nil, fmt.Errorf("%s: invalid port range %q", context, token)
			}
			intervals = append(intervals, PortRange{Low: low, High: high})
			continue
		}
		port, err := parseUnsignedDecimal(token)
		if err != nil || port < 1 || port > 65535 {
			return nil, fmt.Errorf("%s: invalid port %q", context, token)
		}
		intervals = append(intervals, PortRange{Low: port, High: port})
	}
	slices.SortFunc(intervals, func(a, b PortRange) int {
		if a.Low != b.Low {
			return a.Low - b.Low
		}
		return a.High - b.High
	})
	merged := make([]PortRange, 0, len(intervals))
	for _, interval := range intervals {
		if len(merged) > 0 && interval.Low <= merged[len(merged)-1].High+1 {
			if interval.High > merged[len(merged)-1].High {
				merged[len(merged)-1].High = interval.High
			}
			continue
		}
		merged = append(merged, interval)
	}
	return merged, nil
}

// PortMatches reports whether packetPort (>0) matches any interval in ranges (nil matches all).
func PortMatches(ranges []PortRange, packetPort int) bool {
	if ranges == nil {
		return true
	}
	if packetPort <= 0 {
		return false
	}
	for _, r := range ranges {
		if r.Low <= packetPort && packetPort <= r.High {
			return true
		}
	}
	return false
}

// ExpandProtocols expands VyOS rule protocols (`tcp_udp`, dual-stack `icmp`) into exact names.
func ExpandProtocols(protocol, family string) []string {
	if protocol == "" {
		return nil
	}
	if protocol == "tcp_udp" {
		return []string{"tcp", "udp"}
	}
	if protocol == "icmp" && family == "ipv6" {
		return []string{"ipv6-icmp"}
	}
	return []string{protocol}
}

// ParseAddrOrPrefix parses either a CIDR prefix or a single IP address into a canonical netip.Prefix.
func ParseAddrOrPrefix(raw string) (netip.Prefix, error) {
	if strings.Contains(raw, "/") {
		prefix, err := netip.ParsePrefix(raw)
		if err != nil {
			return netip.Prefix{}, err
		}
		return prefix.Masked(), nil
	}
	addr, err := netip.ParseAddr(raw)
	if err != nil {
		return netip.Prefix{}, err
	}
	return netip.PrefixFrom(addr, addr.BitLen()), nil
}

func parseUnsignedDecimal(s string) (int, error) {
	if s == "" {
		return 0, fmt.Errorf("empty integer")
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return 0, fmt.Errorf("non-decimal character in %q", s)
		}
	}
	return strconv.Atoi(s)
}
