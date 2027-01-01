package openbao

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
)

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
	err = client.WithToken(context.Background(), TokenSource{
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

func TestWithTokenPrefersVaultTokenWithoutRevoking(t *testing.T) {
	var called atomic.Bool
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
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
	if err := client.WithToken(context.Background(), TokenSource{}, func(token string) error {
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

func TestRequestSanitizesTokenOnHTTPError(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "denied for secret-tok", http.StatusForbidden)
	}))
	defer srv.Close()

	client, err := NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}
	err = client.Request(context.Background(), http.MethodGet, "/v1/secret", "secret-tok", nil, nil)
	if err == nil {
		t.Fatalf("Request succeeded, want error")
	}
	if strings.Contains(err.Error(), "secret-tok") {
		t.Errorf("error leaked token: %v", err)
	}
	if !strings.Contains(err.Error(), "[REDACTED]") {
		t.Errorf("error did not redact token: %v", err)
	}
}
