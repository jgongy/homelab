package mcp

import (
	"bytes"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
	"github.com/jackie/homelab/tools/internal/cli"
)

func TestBuildSessionsAndSelection(t *testing.T) {
	refresh := []oauthToken{
		{
			PK:      10,
			User:    oauthUser{Username: "alice"},
			IDToken: idTokenClaims{AuthTime: new(int64(1700000000)), PreferredUsername: "alice"},
			Expires: "2027-01-02T00:00:00Z",
			Scope:   []string{"openid", "offline_access"},
		},
		{
			PK:      11,
			User:    oauthUser{Username: "bob"},
			IDToken: idTokenClaims{AuthTime: new(int64(1700000500))},
			Expires: "2027-01-01T00:00:00Z",
			Revoked: true,
			Scope:   []string{"openid"},
		},
	}
	access := []oauthToken{
		{
			PK:      20,
			User:    oauthUser{Username: "alice"},
			IDToken: idTokenClaims{AuthTime: new(int64(1700000000))},
			Expires: "2027-01-01T12:15:00Z",
			Scope:   []string{"openid", "profile"},
		},
		{
			// Shares PK=10 with alice's refresh token, but belongs to bob's session.
			PK:      10,
			User:    oauthUser{Username: "bob"},
			IDToken: idTokenClaims{AuthTime: new(int64(1700000500))},
			Expires: "2027-01-01T12:15:00Z",
			Scope:   []string{"openid"},
		},
	}

	sessions := buildSessions(refresh, access, "alice", false)
	if len(sessions) != 1 {
		t.Fatalf("got %d active alice sessions, want 1", len(sessions))
	}
	if diff := cmp.Diff([]int{10}, sessions[0].RefreshPKs); diff != "" {
		t.Errorf("RefreshPKs mismatch:\n%s", diff)
	}
	if diff := cmp.Diff([]int{20}, sessions[0].AccessPKs); diff != "" {
		t.Errorf("AccessPKs mismatch:\n%s", diff)
	}
	if diff := cmp.Diff([]string{"offline_access", "openid", "profile"}, sessions[0].Scopes); diff != "" {
		t.Errorf("Scopes mismatch:\n%s", diff)
	}

	// Ambiguous --id across refresh and access tables from different sessions must error.
	if _, _, err := selectTokensForRevocation(refresh, access, revokeSelector{TokenID: new(10)}); err == nil || !strings.Contains(err.Error(), "different sessions") {
		t.Errorf("ambiguous --id err = %v, want different sessions error", err)
	}

	// Unambiguous --id on access token PK=20 expands to alice's full session.
	rPKs, aPKs, err := selectTokensForRevocation(refresh, access, revokeSelector{TokenID: new(20)})
	if err != nil {
		t.Fatalf("selectTokensForRevocation(--id 20): %v", err)
	}
	if diff := cmp.Diff([]int{10}, rPKs); diff != "" {
		t.Errorf("refresh PKs mismatch:\n%s", diff)
	}
	if diff := cmp.Diff([]int{20}, aPKs); diff != "" {
		t.Errorf("access PKs mismatch:\n%s", diff)
	}

	// --session + --user disambiguates cleanly.
	rPKs, aPKs, err = selectTokensForRevocation(refresh, access, revokeSelector{SessionAuthTime: new(int64(1700000500)), User: "bob"})
	if err != nil {
		t.Fatalf("selectTokensForRevocation(--session --user): %v", err)
	}
	if diff := cmp.Diff([]int{11}, rPKs); diff != "" {
		t.Errorf("bob refresh PKs mismatch:\n%s", diff)
	}
	if diff := cmp.Diff([]int{10}, aPKs); diff != "" {
		t.Errorf("bob access PKs mismatch:\n%s", diff)
	}
}

func TestMaxExpiryHandlesFarFutureDates(t *testing.T) {
	got := maxExpiry([]string{"2027-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2030-06-01T00:00:00Z"})
	if got != "9999-12-31T23:59:59Z" {
		t.Errorf("maxExpiry = %q, want 9999-12-31T23:59:59Z", got)
	}
}

func TestRunRevokeValidatesSelectorsBeforeNetwork(t *testing.T) {
	var stderr bytes.Buffer
	err := runRevoke(t.Context(), cli.Env{Stderr: &stderr}, []string{"--user", "alice", "--all"})
	exitErr, ok := errors.AsType[*cli.ExitError](err)
	if !ok || exitErr.Code != 2 {
		t.Fatalf("err = %v, want *cli.ExitError{Code: 2}", err)
	}
}

func TestExecuteSessionsAndRevokeAndPaginationLoop(t *testing.T) {
	var ops []string
	var loopMode bool
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer revoker-tok" {
			http.Error(w, "bad token revoker-tok", http.StatusUnauthorized)
			return
		}
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/api/v3/providers/oauth2/":
			next := 0
			if loopMode {
				next = 1
			}
			_ = json.NewEncoder(w).Encode(map[string]any{
				"results":    []map[string]any{{"pk": 7, "name": "homelab-mcp"}},
				"pagination": map[string]any{"next": next},
			})
		case r.Method == http.MethodGet && r.URL.Path == "/api/v3/oauth2/refresh_tokens/":
			if r.URL.Query().Get("page") == "1" {
				_ = json.NewEncoder(w).Encode(map[string]any{
					"results":    []map[string]any{{"pk": 101, "user": map[string]any{"username": "jackie"}, "id_token": `{"auth_time": 1000}`}},
					"pagination": map[string]any{"next": 2},
				})
				return
			}
			_ = json.NewEncoder(w).Encode(map[string]any{
				"results":    []map[string]any{{"pk": 102, "user": map[string]any{"username": "jackie"}, "id_token": `{"auth_time": 1000}`}},
				"pagination": map[string]any{"next": 0},
			})
		case r.Method == http.MethodGet && r.URL.Path == "/api/v3/oauth2/access_tokens/":
			_ = json.NewEncoder(w).Encode(map[string]any{
				"results":    []map[string]any{{"pk": 201, "user": map[string]any{"username": "jackie"}, "id_token": `{"auth_time": 1000}`}},
				"pagination": map[string]any{"next": 0},
			})
		case r.Method == http.MethodDelete:
			ops = append(ops, r.URL.Path)
			w.WriteHeader(http.StatusNoContent)
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	client, err := newAuthentikClient(srv.URL, "revoker-tok", srv.Client())
	if err != nil {
		t.Fatalf("newAuthentikClient: %v", err)
	}

	// Sessions table output.
	var sessOut bytes.Buffer
	if err := executeSessions(t.Context(), client, "homelab-mcp", "", false, false, &sessOut); err != nil {
		t.Fatalf("executeSessions: %v", err)
	}
	if !strings.Contains(sessOut.String(), "SESSION") || !strings.Contains(sessOut.String(), "101,102") {
		t.Errorf("unexpected sessions table:\n%s", sessOut.String())
	}

	// Dry-run performs zero DELETE calls.
	var dryOut bytes.Buffer
	if err := executeRevoke(t.Context(), client, "homelab-mcp", revokeSelector{RevokeAll: true}, true, false, &dryOut); err != nil {
		t.Fatalf("executeRevoke(dryRun): %v", err)
	}
	if len(ops) != 0 || !strings.Contains(dryOut.String(), "Would revoke") {
		t.Errorf("dryRun ops=%v out=%q", ops, dryOut.String())
	}

	// Real revoke deletes refresh tokens before access tokens.
	var stdout bytes.Buffer
	if err := executeRevoke(t.Context(), client, "homelab-mcp", revokeSelector{RevokeAll: true}, false, false, &stdout); err != nil {
		t.Fatalf("executeRevoke: %v", err)
	}
	wantOps := []string{
		"/api/v3/oauth2/refresh_tokens/101/",
		"/api/v3/oauth2/refresh_tokens/102/",
		"/api/v3/oauth2/access_tokens/201/",
	}
	if diff := cmp.Diff(wantOps, ops); diff != "" {
		t.Errorf("revocation order mismatch (-want +got):\n%s", diff)
	}

	// Pagination loop guard.
	loopMode = true
	if _, err := client.findProviderPK(t.Context(), "homelab-mcp"); err == nil || !strings.Contains(err.Error(), "pagination loop") {
		t.Errorf("loop guard err = %v, want pagination loop error", err)
	}
}
