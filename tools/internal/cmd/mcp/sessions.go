package mcp

import (
	"cmp"
	"encoding/json"
	"fmt"
	"maps"
	"slices"
	"strconv"
	"strings"
	"time"
)

type tokenMeta struct {
	Kind      string
	PK        int
	User      string
	AuthTime  *int64
	Expires   string
	IsExpired bool
	Revoked   bool
	Scopes    []string
}

type sessionView struct {
	Session        string   `json:"session"`
	User           string   `json:"user"`
	AuthTime       *int64   `json:"auth_time"`
	LoggedInUTC    string   `json:"logged_in_utc"`
	RefreshPKs     []int    `json:"refresh_pks"`
	AccessPKs      []int    `json:"access_pks"`
	RefreshExpires string   `json:"refresh_expires"`
	AccessExpires  string   `json:"access_expires"`
	Scopes         []string `json:"scopes"`
	Inactive       bool     `json:"inactive"`
}

func parseIDToken(raw any) map[string]any {
	switch v := raw.(type) {
	case map[string]any:
		return v
	case string:
		if strings.TrimSpace(v) == "" {
			return nil
		}
		var out map[string]any
		if err := json.Unmarshal([]byte(v), &out); err == nil {
			return out
		}
	}
	return nil
}

func extractTokenMeta(raw map[string]any, kind string) (tokenMeta, error) {
	pk, ok := asInt(raw["pk"])
	if !ok {
		return tokenMeta{}, fmt.Errorf("token record missing integer pk")
	}
	claims := parseIDToken(raw["id_token"])
	userObj, _ := raw["user"].(map[string]any)

	username := firstNonEmptyString(
		userObj["username"],
		claims["preferred_username"],
		claims["email"],
		claims["sub"],
	)
	if username == "" {
		username = "unknown"
	}

	var authTime *int64
	if rawAT, ok := claims["auth_time"]; ok {
		if n, ok := asInt64(rawAT); ok {
			authTime = &n
		}
	}

	expires := "-"
	if expStr, ok := raw["expires"].(string); ok && expStr != "" {
		expires = expStr
	}

	var scopes []string
	if rawScopes, ok := raw["scope"].([]any); ok {
		for _, s := range rawScopes {
			if str, ok := s.(string); ok && str != "" {
				scopes = append(scopes, str)
			}
		}
	}

	isExpired, _ := raw["is_expired"].(bool)
	revoked, _ := raw["revoked"].(bool)

	return tokenMeta{
		Kind:      kind,
		PK:        pk,
		User:      username,
		AuthTime:  authTime,
		Expires:   expires,
		IsExpired: isExpired,
		Revoked:   revoked,
		Scopes:    scopes,
	}, nil
}

func asInt64(v any) (int64, bool) {
	switch n := v.(type) {
	case int:
		return int64(n), true
	case int64:
		return n, true
	case float64:
		return int64(n), true
	}
	return 0, false
}

func firstNonEmptyString(values ...any) string {
	for _, v := range values {
		if s, ok := v.(string); ok && s != "" {
			return s
		}
	}
	return ""
}

func formatUTC(ts *int64) string {
	if ts == nil {
		return "-"
	}
	return time.Unix(*ts, 0).UTC().Format("2006-01-02 15:04:05Z")
}

func maxExpiry(values []string) string {
	if len(values) == 0 {
		return "-"
	}
	best := values[0]
	bestTS := parseISOTime(best)
	for _, v := range values[1:] {
		ts := parseISOTime(v)
		if ts > bestTS || (ts == bestTS && v > best) {
			best = v
			bestTS = ts
		}
	}
	return best
}

func parseISOTime(value string) int64 {
	if value == "" || value == "-" {
		return -1
	}
	for _, layout := range []string{time.RFC3339Nano, time.RFC3339} {
		if t, err := time.Parse(layout, value); err == nil {
			return t.UnixNano()
		}
	}
	return -1
}

type sessionGroupKey struct {
	User        string
	HasAuthTime bool
	AuthTime    int64
	Kind        string
	PK          int
}

func buildSessions(refreshTokens, accessTokens []map[string]any, userFilter string, includeRevoked bool) ([]sessionView, error) {
	type accumulator struct {
		session     string
		user        string
		authTime    *int64
		refreshPKs  []int
		accessPKs   []int
		refreshExp  []string
		accessExp   []string
		scopes      map[string]bool
		allInactive bool
	}

	grouped := make(map[sessionGroupKey]*accumulator)
	datasets := []struct {
		kind    string
		records []map[string]any
	}{
		{"refresh", refreshTokens},
		{"access", accessTokens},
	}

	for _, ds := range datasets {
		for _, raw := range ds.records {
			meta, err := extractTokenMeta(raw, ds.kind)
			if err != nil {
				return nil, err
			}
			if userFilter != "" && meta.User != userFilter {
				continue
			}
			if !includeRevoked && (meta.Revoked || meta.IsExpired) {
				continue
			}

			var key sessionGroupKey
			var sessionLabel string
			if meta.AuthTime != nil {
				key = sessionGroupKey{User: meta.User, HasAuthTime: true, AuthTime: *meta.AuthTime}
				sessionLabel = strconv.FormatInt(*meta.AuthTime, 10)
			} else {
				key = sessionGroupKey{User: meta.User, Kind: meta.Kind, PK: meta.PK}
				sessionLabel = fmt.Sprintf("%s-%d", meta.Kind, meta.PK)
			}

			entry := grouped[key]
			if entry == nil {
				entry = &accumulator{
					session:     sessionLabel,
					user:        meta.User,
					authTime:    meta.AuthTime,
					scopes:      make(map[string]bool),
					allInactive: true,
				}
				grouped[key] = entry
			}

			if ds.kind == "refresh" {
				entry.refreshPKs = append(entry.refreshPKs, meta.PK)
				entry.refreshExp = append(entry.refreshExp, meta.Expires)
			} else {
				entry.accessPKs = append(entry.accessPKs, meta.PK)
				entry.accessExp = append(entry.accessExp, meta.Expires)
			}
			for _, sc := range meta.Scopes {
				entry.scopes[sc] = true
			}
			if !meta.Revoked && !meta.IsExpired {
				entry.allInactive = false
			}
		}
	}

	sessions := make([]sessionView, 0, len(grouped))
	for _, entry := range grouped {
		slices.Sort(entry.refreshPKs)
		slices.Sort(entry.accessPKs)
		refreshPKs := entry.refreshPKs
		if refreshPKs == nil {
			refreshPKs = []int{}
		}
		accessPKs := entry.accessPKs
		if accessPKs == nil {
			accessPKs = []int{}
		}
		scopes := slices.Sorted(maps.Keys(entry.scopes))
		if scopes == nil {
			scopes = []string{}
		}
		sessions = append(sessions, sessionView{
			Session:        entry.session,
			User:           entry.user,
			AuthTime:       entry.authTime,
			LoggedInUTC:    formatUTC(entry.authTime),
			RefreshPKs:     refreshPKs,
			AccessPKs:      accessPKs,
			RefreshExpires: maxExpiry(entry.refreshExp),
			AccessExpires:  maxExpiry(entry.accessExp),
			Scopes:         scopes,
			Inactive:       entry.allInactive,
		})
	}

	slices.SortFunc(sessions, func(a, b sessionView) int {
		var aAT, bAT int64
		if a.AuthTime != nil {
			aAT = *a.AuthTime
		}
		if b.AuthTime != nil {
			bAT = *b.AuthTime
		}
		if c := cmp.Compare(bAT, aAT); c != 0 {
			return c
		}
		if c := cmp.Compare(a.User, b.User); c != 0 {
			return c
		}
		return cmp.Compare(a.Session, b.Session)
	})
	return sessions, nil
}

type revokeSelector struct {
	TokenID         *int
	SessionAuthTime *int64
	User            string
	RevokeAll       bool
}

func selectTokensForRevocation(refreshTokens, accessTokens []map[string]any, sel revokeSelector) (refreshPKs, accessPKs []int, err error) {
	modes := 0
	if sel.TokenID != nil {
		modes++
	}
	if sel.SessionAuthTime != nil {
		modes++
	}
	if sel.User != "" && sel.SessionAuthTime == nil {
		modes++
	}
	if sel.RevokeAll {
		modes++
	}
	if modes != 1 {
		return nil, nil, fmt.Errorf("specify exactly one selector: --id, --session [--user], --user, or --all")
	}
	if sel.User != "" && (sel.TokenID != nil || sel.RevokeAll) {
		return nil, nil, fmt.Errorf("--user cannot be combined with --id or --all")
	}

	refreshMeta := make([]tokenMeta, 0, len(refreshTokens))
	for _, r := range refreshTokens {
		m, err := extractTokenMeta(r, "refresh")
		if err != nil {
			return nil, nil, err
		}
		refreshMeta = append(refreshMeta, m)
	}
	accessMeta := make([]tokenMeta, 0, len(accessTokens))
	for _, a := range accessTokens {
		m, err := extractTokenMeta(a, "access")
		if err != nil {
			return nil, nil, err
		}
		accessMeta = append(accessMeta, m)
	}

	if sel.RevokeAll {
		return uniqueSortedPKs(refreshMeta, func(tokenMeta) bool { return true }),
			uniqueSortedPKs(accessMeta, func(tokenMeta) bool { return true }),
			nil
	}

	if sel.SessionAuthTime != nil {
		targetAT := *sel.SessionAuthTime
		match := func(m tokenMeta) bool {
			return m.AuthTime != nil && *m.AuthTime == targetAT && (sel.User == "" || m.User == sel.User)
		}
		return uniqueSortedPKs(refreshMeta, match), uniqueSortedPKs(accessMeta, match), nil
	}

	if sel.User != "" {
		match := func(m tokenMeta) bool { return m.User == sel.User }
		return uniqueSortedPKs(refreshMeta, match), uniqueSortedPKs(accessMeta, match), nil
	}

	targetID := *sel.TokenID
	var anchor *tokenMeta
	for i := range refreshMeta {
		if refreshMeta[i].PK == targetID {
			anchor = &refreshMeta[i]
			break
		}
	}
	if anchor == nil {
		for i := range accessMeta {
			if accessMeta[i].PK == targetID {
				anchor = &accessMeta[i]
				break
			}
		}
	}
	if anchor == nil {
		return nil, nil, fmt.Errorf("token pk=%d was not found for this provider", targetID)
	}

	if anchor.AuthTime != nil {
		anchorAT := *anchor.AuthTime
		anchorUser := anchor.User
		match := func(m tokenMeta) bool {
			return m.User == anchorUser && m.AuthTime != nil && *m.AuthTime == anchorAT
		}
		return uniqueSortedPKs(refreshMeta, match), uniqueSortedPKs(accessMeta, match), nil
	}
	if anchor.Kind == "refresh" {
		return []int{anchor.PK}, []int{}, nil
	}
	return []int{}, []int{anchor.PK}, nil
}

func uniqueSortedPKs(items []tokenMeta, match func(tokenMeta) bool) []int {
	seen := make(map[int]bool)
	for _, m := range items {
		if match(m) {
			seen[m.PK] = true
		}
	}
	out := slices.Sorted(maps.Keys(seen))
	if out == nil {
		return []int{}
	}
	return out
}
