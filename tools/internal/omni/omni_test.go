package omni

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestFetchServiceAccount(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/infra/data/omni/sa/ansible" {
			http.NotFound(w, r)
			return
		}
		if r.Header.Get("X-Vault-Token") != "vault-tok" {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"data": map[string]any{
				"data": map[string]string{
					"endpoint":            "https://omni.internal.jackie.gg",
					"service_account_key": "sa-key-value",
				},
			},
		})
	}))
	defer srv.Close()

	t.Setenv("VAULT_TOKEN", "vault-tok")
	sa, err := FetchServiceAccount(context.Background(), Options{
		OpenBaoAddr: srv.URL,
		HTTPClient:  srv.Client(),
	})
	if err != nil {
		t.Fatalf("FetchServiceAccount: %v", err)
	}
	want := ServiceAccount{
		Endpoint:          "https://omni.internal.jackie.gg",
		ServiceAccountKey: "sa-key-value",
	}
	if diff := cmp.Diff(want, sa); diff != "" {
		t.Errorf("FetchServiceAccount mismatch (-want +got):\n%s", diff)
	}
}

func TestMergeEnv(t *testing.T) {
	base := []string{"PATH=/usr/bin", "OMNI_ENDPOINT=old", "KEEP=1"}
	got := MergeEnv(base, map[string]string{
		"OMNI_ENDPOINT":            "https://new",
		"OMNI_SERVICE_ACCOUNT_KEY": "secret",
	})
	want := []string{"PATH=/usr/bin", "OMNI_ENDPOINT=https://new", "KEEP=1", "OMNI_SERVICE_ACCOUNT_KEY=secret"}
	if diff := cmp.Diff(want, got); diff != "" {
		t.Errorf("MergeEnv mismatch (-want +got):\n%s", diff)
	}
}
