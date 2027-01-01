package openbao

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
)

func TestNewClientURLValidation(t *testing.T) {
	for _, bad := range []string{"", "ftp://bao.example", "https://bao.example?foo=1", "https://bao.example#frag", "://bad"} {
		if _, err := NewClient(bad, nil); err == nil {
			t.Errorf("NewClient(%q) succeeded, want error", bad)
		}
	}
}

func TestWithTokenAppRoleAndRevoke(t *testing.T) {
	var revoked atomic.Bool
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v1/auth/approle/login":
			var body map[string]string
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
				t.Errorf("decode login body: %v", err)
			}
			if body["role_id"] != "rid" || body["secret_id"] != "sid" {
				http.Error(w, "bad creds", http.StatusUnauthorized)
				return
			}
			_ = json.NewEncoder(w).Encode(map[string]any{
				"auth": map[string]string{"client_token": "tok-123"},
			})
		case "/v1/auth/token/revoke-self":
			if r.Header.Get("X-Vault-Token") != "tok-123" {
				http.Error(w, "wrong token", http.StatusForbidden)
				return
			}
			revoked.Store(true)
			w.WriteHeader(http.StatusNoContent)
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	t.Setenv("VAULT_TOKEN", "")
	t.Setenv("TEST_ROLE_ID", "rid")
	t.Setenv("TEST_SECRET_ID", "sid")

	client, err := NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}

	var gotToken string
	err = client.WithToken(t.Context(), TokenSource{
		EnvRoleIDKey:   "TEST_ROLE_ID",
		EnvSecretIDKey: "TEST_SECRET_ID",
	}, func(token string) error {
		gotToken = token
		return errors.New("callback failure")
	})
	if err == nil || !strings.Contains(err.Error(), "callback failure") {
		t.Fatalf("WithToken error = %v, want callback failure", err)
	}
	if gotToken != "tok-123" {
		t.Errorf("token = %q, want tok-123", gotToken)
	}
	if !revoked.Load() {
		t.Errorf("expected temporary token to be revoked even when callback failed")
	}
}

func TestWithTokenRejectsPartialAppRoleEnv(t *testing.T) {
	t.Setenv("VAULT_TOKEN", "")
	t.Setenv("TEST_ROLE_ID", "rid-only")
	t.Setenv("TEST_SECRET_ID", "")

	client, err := NewClient("https://openbao.example", nil)
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}
	err = client.WithToken(t.Context(), TokenSource{
		EnvRoleIDKey:   "TEST_ROLE_ID",
		EnvSecretIDKey: "TEST_SECRET_ID",
	}, func(string) error { return nil })
	if err == nil || !strings.Contains(err.Error(), "must be set together") {
		t.Fatalf("WithToken(partial env) error = %v, want must be set together", err)
	}
}

func TestWithTokenPrefersVaultTokenWithoutRevoking(t *testing.T) {
	var called atomic.Bool
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		called.Store(true)
		w.WriteHeader(http.StatusNoContent)
	}))
	defer srv.Close()

	t.Setenv("VAULT_TOKEN", "env-token")
	client, err := NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}

	var got string
	if err := client.WithToken(t.Context(), TokenSource{}, func(token string) error {
		got = token
		return nil
	}); err != nil {
		t.Fatalf("WithToken: %v", err)
	}
	if got != "env-token" {
		t.Errorf("token = %q, want env-token", got)
	}
	if called.Load() {
		t.Errorf("expected no OpenBao login or revoke calls when VAULT_TOKEN is set")
	}
}

func TestRequestAndLoginSanitizeSecrets(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/v1/auth/approle/login" {
			http.Error(w, "invalid secret_id super-secret-id for role super-role-id", http.StatusBadRequest)
			return
		}
		http.Error(w, "denied for secret-tok", http.StatusForbidden)
	}))
	defer srv.Close()

	client, err := NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}

	err = client.Request(t.Context(), http.MethodGet, "/v1/secret", "secret-tok", nil, nil)
	if err == nil || strings.Contains(err.Error(), "secret-tok") || !strings.Contains(err.Error(), "[REDACTED]") {
		t.Errorf("Request error = %v, want token redacted", err)
	}

	_, err = client.LoginAppRole(t.Context(), "super-role-id", "super-secret-id")
	if err == nil || strings.Contains(err.Error(), "super-secret-id") || strings.Contains(err.Error(), "super-role-id") {
		t.Errorf("LoginAppRole error = %v, want role_id and secret_id redacted", err)
	}
}
