package harborlogin

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestParseBearerChallenge(t *testing.T) {
	hdr := `Bearer realm="https://harbor.example/service/token",service="harbor-registry",scope="repository:artifacts/app:pull"`
	got := parseBearerChallenge(hdr)
	want := map[string]string{
		"realm":   "https://harbor.example/service/token",
		"service": "harbor-registry",
		"scope":   "repository:artifacts/app:pull",
	}
	if diff := cmp.Diff(want, got); diff != "" {
		t.Errorf("parseBearerChallenge mismatch (-want +got):\n%s", diff)
	}
	if got := parseBearerChallenge("Basic realm=\"test\""); got != nil {
		t.Errorf("non-bearer challenge returned %v, want nil", got)
	}
}

func TestVerifyHarborCredentials(t *testing.T) {
	var srv *httptest.Server
	srv = httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/v2/":
			if r.Header.Get("Authorization") == "Bearer tok-xyz" {
				w.WriteHeader(http.StatusOK)
				return
			}
			w.Header().Set("WWW-Authenticate", `Bearer realm="`+srv.URL+`/service/token",service="harbor-registry"`)
			w.WriteHeader(http.StatusUnauthorized)
		case "/service/token":
			wantBasic := "Basic " + base64.StdEncoding.EncodeToString([]byte("robot$pull:s3cr3t"))
			if r.Header.Get("Authorization") != wantBasic {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			if r.URL.Query().Get("scope") != "repository:artifacts/bot:pull" {
				http.Error(w, "missing scope", http.StatusBadRequest)
				return
			}
			_ = json.NewEncoder(w).Encode(map[string]string{"token": "tok-xyz"})
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	host := strings.TrimPrefix(srv.URL, "https://")
	if err := verifyHarborCredentials(context.Background(), srv.Client(), host, "robot$pull", "s3cr3t", "artifacts/bot"); err != nil {
		t.Fatalf("verifyHarborCredentials: %v", err)
	}
	if err := verifyHarborCredentials(context.Background(), srv.Client(), host, "robot$pull", "wrong", "artifacts/bot"); err == nil {
		t.Fatalf("expected error on wrong password")
	}
}

func TestWriteAuthFilePreservesExistingAndPermissions(t *testing.T) {
	dir := t.TempDir()
	authPath := filepath.Join(dir, "containers", "auth.json")
	if err := os.MkdirAll(filepath.Dir(authPath), 0o755); err != nil {
		t.Fatalf("MkdirAll: %v", err)
	}
	initial := `{"auths":{"ghcr.io":{"auth":"ZXhpc3Rpbmc="}},"credHelpers":{"gcr.io":"gcloud"}}`
	if err := os.WriteFile(authPath, []byte(initial), 0o644); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}

	if err := writeAuthFile(authPath, "harbor.example", "robot$pull", "pw123"); err != nil {
		t.Fatalf("writeAuthFile: %v", err)
	}

	dirInfo, err := os.Stat(filepath.Dir(authPath))
	if err != nil {
		t.Fatalf("Stat(dir): %v", err)
	}
	if dirInfo.Mode().Perm() != 0o700 {
		t.Errorf("dir mode = %o, want 0700", dirInfo.Mode().Perm())
	}
	fileInfo, err := os.Stat(authPath)
	if err != nil {
		t.Fatalf("Stat(file): %v", err)
	}
	if fileInfo.Mode().Perm() != 0o600 {
		t.Errorf("file mode = %o, want 0600", fileInfo.Mode().Perm())
	}

	raw, err := os.ReadFile(authPath)
	if err != nil {
		t.Fatalf("ReadFile: %v", err)
	}
	var got map[string]any
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("Unmarshal: %v", err)
	}
	auths := got["auths"].(map[string]any)
	if auths["ghcr.io"].(map[string]any)["auth"] != "ZXhpc3Rpbmc=" {
		t.Errorf("existing ghcr.io entry was not preserved")
	}
	wantEnc := base64.StdEncoding.EncodeToString([]byte("robot$pull:pw123"))
	if auths["harbor.example"].(map[string]any)["auth"] != wantEnc {
		t.Errorf("harbor.example auth = %v, want %s", auths["harbor.example"], wantEnc)
	}
}
