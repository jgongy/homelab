package diff

import (
	"cmp"
	"fmt"
	"slices"
	"strings"

	"github.com/google/shlex"
)

type parsedSetLine struct {
	raw  string
	path []string
}

func pathKey(path []string) string {
	return strings.Join(path, "\x00")
}

func prefixMatches(path []string, prefixes [][]string) bool {
	for _, prefix := range prefixes {
		if len(path) >= len(prefix) && slices.Equal(path[:len(prefix)], prefix) {
			return true
		}
	}
	return false
}

func matchesPattern(path, pattern []string) bool {
	if len(path) != len(pattern) {
		return false
	}
	for i, expected := range pattern {
		if expected != "" && expected != path[i] {
			return false
		}
	}
	return true
}

func findDeletedObjectPrefix(runningPath []string, desiredPrefixes map[string]struct{}) string {
	for _, pattern := range collapsibleObjectPatterns {
		n := len(pattern)
		if len(runningPath) >= n && matchesPattern(runningPath[:n], pattern) {
			candidate := runningPath[:n]
			if _, exists := desiredPrefixes[pathKey(candidate)]; !exists {
				return "delete " + strings.Join(candidate, " ")
			}
		}
	}
	return ""
}

func isValuelessLeaf(path []string) bool {
	n := len(path)
	if _, ok := valuelessLastTokens[path[n-1]]; ok {
		return true
	}
	if n >= 3 && path[n-3] == "ipv6" && path[n-2] == "address" && path[n-1] == "autoconf" {
		return true
	}
	if n >= 2 && path[n-2] == "address" && path[n-1] == "web" {
		return true
	}
	return false
}

func buildLeafDelete(runningPath []string, desiredPrefixes map[string]struct{}) (string, error) {
	if isValuelessLeaf(runningPath) {
		return "delete " + strings.Join(runningPath, " "), nil
	}
	if len(runningPath) < 2 {
		return "", nil
	}
	keyPath := runningPath[:len(runningPath)-1]
	for _, pattern := range multiValuePatterns {
		if matchesPattern(keyPath, pattern) {
			val := runningPath[len(runningPath)-1]
			if strings.Contains(val, "'") {
				return "", fmt.Errorf("unsupported single quote in VyOS value %q", val)
			}
			return fmt.Sprintf("delete %s '%s'", strings.Join(keyPath, " "), val), nil
		}
	}
	// VyOS rejects `delete <single-value-leaf> <val>`; omit the value and skip if `set` overwrites it.
	if _, exists := desiredPrefixes[pathKey(keyPath)]; !exists {
		return "delete " + strings.Join(keyPath, " "), nil
	}
	return "", nil
}

func deletePriority(cmd string) int {
	tokens, err := shlex.Split(cmd)
	if err != nil || len(tokens) < 2 {
		return 60
	}
	path := tokens[1:]
	switch {
	case path[0] == "firewall":
		if len(path) >= 2 && path[1] == "group" {
			return 12
		}
		if len(path) >= 2 && path[1] == "global-options" {
			return 11
		}
		return 10
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "bgp":
		if len(path) >= 3 && path[2] == "neighbor" {
			return 20
		}
		return 21
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "bfd":
		if len(path) >= 3 && path[2] == "peer" {
			return 22
		}
		return 23
	case path[0] == "policy":
		return 24
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "static":
		return 25
	case path[0] == "service" || path[0] == "nat" || path[0] == "nat64" || path[0] == "nat66":
		return 30
	case len(path) >= 2 && path[0] == "high-availability" && path[1] == "vrrp":
		if len(path) >= 3 && path[2] == "sync-group" {
			return 40
		}
		return 41
	case path[0] == "interfaces":
		if len(path) >= 4 && path[2] == "eth1" && path[3] == "dhcpv6-options" {
			return 50
		}
		if len(path) >= 4 && path[2] == "eth0" && path[3] == "vif" {
			return 51
		}
		if len(path) >= 2 && path[1] == "wireguard" {
			if len(path) >= 4 && path[3] == "peer" {
				return 52
			}
			return 53
		}
		return 54
	default:
		return 60
	}
}

func setPriority(cmd string) int {
	tokens, err := shlex.Split(cmd)
	if err != nil || len(tokens) < 2 {
		return 70
	}
	path := tokens[1:]
	switch {
	case path[0] == "system":
		return 10
	case path[0] == "interfaces":
		return 20
	case len(path) >= 2 && path[0] == "high-availability" && path[1] == "vrrp":
		if len(path) >= 3 && path[2] == "group" {
			return 30
		}
		return 31
	case path[0] == "policy":
		return 40
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "bfd":
		if len(path) >= 3 && path[2] == "profile" {
			return 41
		}
		return 42
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "bgp":
		return 43
	case len(path) >= 2 && path[0] == "protocols" && path[1] == "static":
		return 44
	case path[0] == "service" || path[0] == "nat" || path[0] == "nat64" || path[0] == "nat66":
		return 50
	case path[0] == "firewall":
		if len(path) >= 2 && (path[1] == "global-options" || path[1] == "group") {
			return 60
		}
		return 61
	default:
		return 70
	}
}

func parseSetLines(lines []string) ([]parsedSetLine, error) {
	parsed := make([]parsedSetLine, 0, len(lines))
	for _, rawLine := range lines {
		trimmed := strings.TrimSpace(rawLine)
		if trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}
		tokens, err := shlex.Split(trimmed)
		if err != nil {
			return nil, fmt.Errorf("parsing line %q: %w", trimmed, err)
		}
		if len(tokens) >= 2 && tokens[0] == "set" {
			parsed = append(parsed, parsedSetLine{raw: trimmed, path: tokens[1:]})
		}
	}
	return parsed, nil
}

// CanonicalBaseLines returns sorted canonical managed base-section paths (joined by NUL),
// excluding preserved OS defaults.
func CanonicalBaseLines(lines []string) ([]string, error) {
	parsed, err := parseSetLines(lines)
	if err != nil {
		return nil, err
	}
	seen := make(map[string]struct{}, len(parsed))
	for _, item := range parsed {
		if !prefixMatches(item.path, basePreservedPrefixes) && prefixMatches(item.path, baseManagedPrefixes) {
			seen[pathKey(item.path)] = struct{}{}
		}
	}
	out := make([]string, 0, len(seen))
	for k := range seen {
		out = append(out, k)
	}
	slices.Sort(out)
	return out, nil
}

// Compute returns ordered delete and set commands for the given managed section ('base' or 'secrets').
func Compute(runningLines, desiredLines []string, section string) ([]string, error) {
	var managed, preserved [][]string
	switch section {
	case "base":
		managed, preserved = baseManagedPrefixes, basePreservedPrefixes
	case "secrets":
		managed, preserved = secretsManagedPrefixes, nil
	default:
		return nil, fmt.Errorf("diff supports only 'base' or 'secrets', got %q", section)
	}

	runningParsed, err := parseSetLines(runningLines)
	if err != nil {
		return nil, err
	}
	desiredParsedAll, err := parseSetLines(desiredLines)
	if err != nil {
		return nil, err
	}

	var runningPaths [][]string
	runningSet := make(map[string]struct{})
	for _, item := range runningParsed {
		if !prefixMatches(item.path, preserved) && prefixMatches(item.path, managed) {
			runningPaths = append(runningPaths, item.path)
			runningSet[pathKey(item.path)] = struct{}{}
		}
	}

	var desiredParsed []parsedSetLine
	desiredSet := make(map[string]struct{})
	desiredPrefixes := make(map[string]struct{})
	for _, item := range desiredParsedAll {
		if !prefixMatches(item.path, preserved) && prefixMatches(item.path, managed) {
			desiredParsed = append(desiredParsed, item)
			desiredSet[pathKey(item.path)] = struct{}{}
			for length := 1; length <= len(item.path); length++ {
				desiredPrefixes[pathKey(item.path[:length])] = struct{}{}
			}
		}
	}

	deleteSet := make(map[string]struct{})
	for _, runPath := range runningPaths {
		if _, exists := desiredSet[pathKey(runPath)]; exists {
			continue
		}
		if objDel := findDeletedObjectPrefix(runPath, desiredPrefixes); objDel != "" {
			deleteSet[objDel] = struct{}{}
			continue
		}
		leafDel, err := buildLeafDelete(runPath, desiredPrefixes)
		if err != nil {
			return nil, err
		}
		if leafDel != "" {
			deleteSet[leafDel] = struct{}{}
		}
	}

	deletes := make([]string, 0, len(deleteSet))
	for cmd := range deleteSet {
		deletes = append(deletes, cmd)
	}
	slices.SortFunc(deletes, func(a, b string) int {
		if c := cmp.Compare(deletePriority(a), deletePriority(b)); c != 0 {
			return c
		}
		return cmp.Compare(a, b)
	})

	var sets []string
	for _, item := range desiredParsed {
		if _, exists := runningSet[pathKey(item.path)]; !exists {
			sets = append(sets, item.raw)
		}
	}
	slices.SortFunc(sets, func(a, b string) int {
		if c := cmp.Compare(setPriority(a), setPriority(b)); c != 0 {
			return c
		}
		return cmp.Compare(a, b)
	})

	return append(deletes, sets...), nil
}
