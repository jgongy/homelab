package mcp

import (
	"cmp"
	"errors"
	"fmt"
	"maps"
	"slices"
	"strconv"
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

func extractTokenMeta(raw oauthToken, kind string) tokenMeta {
	username := firstNonEmpty(
		raw.User.Username,
		raw.IDToken.PreferredUsername,
		raw.IDToken.Email,
		raw.IDToken.Sub,
	)
	if username == "" {
		username = "unknown"
	}

	expires := raw.Expires
	if expires == "" {
		expires = "-"
	}

	var scopes []string
	for _, s := range raw.Scope {
		if s != "" {
			scopes = append(scopes, s)
		}
	}

	return tokenMeta{
		Kind:      kind,
		PK:        raw.PK,
		User:      username,
		AuthTime:  raw.IDToken.AuthTime,
		Expires:   expires,
		IsExpired: raw.IsExpired,
		Revoked:   raw.Revoked,
		Scopes:    scopes,
	}
}

func extractAllTokens(tokens []oauthToken, kind string) []tokenMeta {
	out := make([]tokenMeta, len(tokens))
	for i, raw := range tokens {
		out[i] = extractTokenMeta(raw, kind)
	}
	return out
}

func firstNonEmpty(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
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
	bestTime, bestOK := parseISOTime(best)
	for _, v := range values[1:] {
		t, ok := parseISOTime(v)
		switch {
		case ok && !bestOK:
			best, bestTime, bestOK = v, t, true
		case ok && bestOK:
			if t.After(bestTime) || (t.Equal(bestTime) && v > best) {
				best, bestTime = v, t
			}
		case !ok && !bestOK && v > best:
			best = v
		}
	}
	return best
}

func parseISOTime(value string) (time.Time, bool) {
	if value == "" || value == "-" {
		return time.Time{}, false
	}
	t, err := time.Parse(time.RFC3339Nano, value)
	if err != nil {
		return time.Time{}, false
	}
	return t, true
}

type sessionGroupKey struct {
	User        string
	HasAuthTime bool
	AuthTime    int64
	Kind        string
	PK          int
}

func buildSessions(refreshTokens, accessTokens []oauthToken, userFilter string, includeRevoked bool) []sessionView {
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
	for _, meta := range append(extractAllTokens(refreshTokens, "refresh"), extractAllTokens(accessTokens, "access")...) {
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

		if meta.Kind == "refresh" {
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
	return sessions
}

type revokeSelector struct {
	TokenID         *int
	SessionAuthTime *int64
	User            string
	RevokeAll       bool
}

func (s revokeSelector) validate() error {
	modes := 0
	if s.TokenID != nil {
		modes++
	}
	if s.SessionAuthTime != nil {
		modes++
	}
	if s.User != "" && s.SessionAuthTime == nil {
		modes++
	}
	if s.RevokeAll {
		modes++
	}
	if modes != 1 {
		return errors.New("specify exactly one selector: --id, --session [--user], --user, or --all")
	}
	return nil
}

func sameSession(a, b tokenMeta) bool {
	return a.User == b.User && a.AuthTime != nil && b.AuthTime != nil && *a.AuthTime == *b.AuthTime
}

func selectTokensForRevocation(refreshTokens, accessTokens []oauthToken, sel revokeSelector) (refreshPKs, accessPKs []int, err error) {
	if err := sel.validate(); err != nil {
		return nil, nil, err
	}

	refreshMeta := extractAllTokens(refreshTokens, "refresh")
	accessMeta := extractAllTokens(accessTokens, "access")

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
	refreshAnchor := findByPK(refreshMeta, targetID)
	accessAnchor := findByPK(accessMeta, targetID)
	if refreshAnchor == nil && accessAnchor == nil {
		return nil, nil, fmt.Errorf("token pk=%d was not found for this provider", targetID)
	}
	if refreshAnchor != nil && accessAnchor != nil && !sameSession(*refreshAnchor, *accessAnchor) {
		return nil, nil, fmt.Errorf(
			"token pk=%d matches both a refresh token (user=%s) and an access token (user=%s) from different sessions; use --session or --user to disambiguate",
			targetID, refreshAnchor.User, accessAnchor.User,
		)
	}

	anchor := refreshAnchor
	if anchor == nil {
		anchor = accessAnchor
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

func findByPK(items []tokenMeta, pk int) *tokenMeta {
	for i := range items {
		if items[i].PK == pk {
			return &items[i]
		}
	}
	return nil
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
