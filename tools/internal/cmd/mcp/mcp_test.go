package mcp

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestBuildSessionsAndSelection(t *testing.T) {
	refresh := []map[string]any{
		{
			"pk":         10,
			"user":       map[string]any{"username": "alice"},
			"id_token":   `{"auth_time": 1700000000, "preferred_username": "alice"}`,
			"expires":    "2027-01-02T00:00:00Z",
			"is_expired": false,
			"revoked":    false,
			"scope":      []any{"openid", "offline_access"},
		},
		{
			"pk":         11,
			"user":       map[string]any{"username": "bob"},
			"id_token":   `{"auth_time": 1700000500}`,
			"expires":    "2027-01-01T00:00:00Z",
			"is_expired": false,
			"revoked":    true,
			"scope":      []any{"openid"},
		},
	}
	access := []map[string]any{
		{
			"pk":         20,
			"user":       map[string]any{"username": "alice"},
			"id_token":   `{"auth_time": 1700000000}`,
			"expires":    "2027-01-01T12:15:00Z",
			"is_expired": false,
			"revoked":    false,
			"scope":      []any{"openid", "profile"},
		},
	}

	sessions, err := buildSessions(refresh, access, "", false)
	if err != nil {
		t.Fatalf("buildSessions: %v", err)
	}
	if len(sessions) != 1 {
		t.Fatalf("got %d active sessions, want 1", len(sessions))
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

	allSessions, err := buildSessions(refresh, access, "", true)
	if err != nil {
		t.Fatalf("buildSessions(includeRevoked): %v", err)
	}
	if len(allSessions) != 2 {
		t.Fatalf("got %d total sessions, want 2", len(allSessions))
	}
	if allSessions[0].User != "bob" || !allSessions[0].Inactive {
		t.Errorf("expected newest session (bob, inactive) first, got %+v", allSessions[0])
	}

	id := 10
	rPKs, aPKs, err := selectTokensForRevocation(refresh, access, revokeSelector{TokenID: &id})
	if err != nil {
		t.Fatalf("selectTokensForRevocation(--id): %v", err)
	}
	if diff := cmp.Diff([]int{10}, rPKs); diff != "" {
		t.Errorf("refresh PKs mismatch:\n%s", diff)
	}
	if diff := cmp.Diff([]int{20}, aPKs); diff != "" {
		t.Errorf("access PKs mismatch:\n%s", diff)
	}
}

func TestExecuteRevokeDeletesRefreshBeforeAccess(t *testing.T) {
	var ops []string
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer revoker-tok" {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/api/v3/providers/oauth2/":
			_ = json.NewEncoder(w).Encode(map[string]any{
				"results":    []map[string]any{{"pk": 7, "name": "homelab-mcp"}},
				"pagination": map[string]any{"next": 0},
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

	var stdout bytes.Buffer
	err = executeRevoke(context.Background(), client, "homelab-mcp", revokeSelector{RevokeAll: true}, false, false, &stdout)
	if err != nil {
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
	if !strings.Contains(stdout.String(), "Revoked 2 refresh token(s)") {
		t.Errorf("stdout = %q, want Revoked summary", stdout.String())
	}
}
