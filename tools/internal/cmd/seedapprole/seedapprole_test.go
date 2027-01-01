package seedapprole

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/google/go-cmp/cmp"
	"github.com/jackie/homelab/tools/internal/openbao"
)

func TestMintAppRoleCredentialsAndBuildManifests(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-Vault-Token") != "tok" {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		switch {
		case r.Method == http.MethodGet && r.URL.Path == "/v1/auth/approle/role/kube-platform-eso-rotator/role-id":
			_ = json.NewEncoder(w).Encode(map[string]any{"data": map[string]string{"role_id": "rid-1"}})
		case r.Method == http.MethodPost && r.URL.Path == "/v1/auth/approle/role/kube-platform-eso-rotator/secret-id":
			_ = json.NewEncoder(w).Encode(map[string]string{})
		case r.Method == http.MethodPost && r.URL.Path == "/v1/auth/approle/role/kube-platform-gateway-tls/secret-id":
			_ = json.NewEncoder(w).Encode(map[string]any{"data": map[string]string{"secret_id": "sid-2"}})
		case r.Method == http.MethodGet && r.URL.Path == "/v1/auth/approle/role/kube-platform-gateway-tls/role-id":
			_ = json.NewEncoder(w).Encode(map[string]any{"data": map[string]string{"role_id": "rid-2"}})
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	client, err := openbao.NewClient(srv.URL, srv.Client())
	if err != nil {
		t.Fatalf("NewClient: %v", err)
	}

	// Leading/trailing slashes on approleMount must be trimmed cleanly.
	creds, err := mintAppRoleCredentials(t.Context(), client, "/approle/", "tok", "kube-platform-gateway-tls")
	if err != nil {
		t.Fatalf("mintAppRoleCredentials: %v", err)
	}
	wantCreds := appRoleCredentials{RoleID: "rid-2", SecretID: "sid-2"}
	if diff := cmp.Diff(wantCreds, creds); diff != "" {
		t.Errorf("creds mismatch (-want +got):\n%s", diff)
	}

	if _, err := mintAppRoleCredentials(t.Context(), client, "///", "tok", "kube-platform-gateway-tls"); err == nil {
		t.Errorf("expected error for empty mount")
	}

	if _, err := mintAppRoleCredentials(t.Context(), client, "approle", "tok", "kube-platform-eso-rotator"); err == nil {
		t.Errorf("expected error when secret_id is missing")
	}

	manifest := buildManifests([]resolvedTarget{{
		Target: appRoleTarget{RoleSuffix: "gateway-tls", Namespace: "external-secrets", SecretName: "openbao-approle-gateway-tls"},
		Creds:  creds,
	}})
	items := manifest["items"].([]any)
	if len(items) != 2 {
		t.Fatalf("len(items) = %d, want 2", len(items))
	}
	secretObj := items[1].(map[string]any)
	if secretObj["kind"] != "Secret" {
		t.Errorf("kind = %v, want Secret", secretObj["kind"])
	}
	sd := secretObj["stringData"].(map[string]string)
	if sd["role_id"] != "rid-2" || sd["secret_id"] != "sid-2" {
		t.Errorf("unexpected stringData: %v", sd)
	}
}
