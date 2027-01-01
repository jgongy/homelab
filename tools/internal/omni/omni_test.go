package omni

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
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
	sa, err := FetchServiceAccount(t.Context(), Options{
		OpenBaoAddr: srv.URL,
		SAPrefix:    "/",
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

func TestFetchServiceAccountRejectsInvalidExplicitRepoRoot(t *testing.T) {
	t.Setenv("VAULT_TOKEN", "vault-tok")
	_, err := FetchServiceAccount(t.Context(), Options{
		OpenBaoAddr: "https://openbao.example",
		RepoRoot:    t.TempDir(),
	})
	if err == nil {
		t.Fatalf("expected error for invalid explicit RepoRoot")
	}
}

func TestMintKubeconfigArgsPermsAndRedaction(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_ = json.NewEncoder(w).Encode(map[string]any{
			"data": map[string]any{
				"data": map[string]string{
					"endpoint":            "https://omni.example",
					"service_account_key": "omni-super-secret",
				},
			},
		})
	}))
	defer srv.Close()
	t.Setenv("VAULT_TOKEN", "vault-tok")

	binDir := t.TempDir()
	fakeBin := filepath.Join(binDir, "omnictl")
	script := `#!/bin/sh
if [ "$4" = "fail-cluster" ]; then
  echo "auth failed with $OMNI_SERVICE_ACCOUNT_KEY" >&2
  printf 'partial' > "$2"
  exit 1
fi
printf 'endpoint=%s args=%s\n' "$OMNI_ENDPOINT" "$*" > "$2"
`
	if err := os.WriteFile(fakeBin, []byte(script), 0o700); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	t.Setenv("PATH", binDir+string(os.PathListSeparator)+os.Getenv("PATH"))

	opts := Options{OpenBaoAddr: srv.URL, HTTPClient: srv.Client()}
	dest := filepath.Join(t.TempDir(), "kc.yaml")
	if err := MintKubeconfig(t.Context(), opts, dest, "kube-platform", "ops", "5m"); err != nil {
		t.Fatalf("MintKubeconfig: %v", err)
	}
	info, err := os.Stat(dest)
	if err != nil {
		t.Fatalf("Stat: %v", err)
	}
	if info.Mode().Perm() != 0o600 {
		t.Errorf("mode = %o, want 0600", info.Mode().Perm())
	}
	content, err := os.ReadFile(dest)
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	if !strings.Contains(string(content), "endpoint=https://omni.example") || !strings.Contains(string(content), "--ttl 5m") {
		t.Errorf("unexpected kubeconfig contents: %s", content)
	}

	failDest := filepath.Join(t.TempDir(), "fail.yaml")
	err = MintKubeconfig(t.Context(), opts, failDest, "fail-cluster", "ops", "5m")
	if err == nil {
		t.Fatalf("expected error for fail-cluster")
	}
	if strings.Contains(err.Error(), "omni-super-secret") {
		t.Errorf("error leaked OMNI_SERVICE_ACCOUNT_KEY: %v", err)
	}
	if _, statErr := os.Stat(failDest); !os.IsNotExist(statErr) {
		t.Errorf("expected partial file %s to be removed on failure", failDest)
	}
}
