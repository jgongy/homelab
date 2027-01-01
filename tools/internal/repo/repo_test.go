package repo

import (
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func createFakeRepo(t *testing.T) string {
	t.Helper()
	root := t.TempDir()
	for _, rel := range []string{AppRoleRelPath, StateBackendRelPath} {
		full := filepath.Join(root, rel)
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			t.Fatalf("MkdirAll(%s): %v", full, err)
		}
		if err := os.WriteFile(full, []byte("test: true\n"), 0o600); err != nil {
			t.Fatalf("WriteFile(%s): %v", full, err)
		}
	}
	return root
}

func TestResolveRootOverrideEnvAndCwdWalk(t *testing.T) {
	fake := createFakeRepo(t)
	nested := filepath.Join(fake, "kubernetes", "scripts")
	if err := os.MkdirAll(nested, 0o755); err != nil {
		t.Fatalf("MkdirAll: %v", err)
	}

	got, err := ResolveRoot(fake)
	if err != nil {
		t.Fatalf("ResolveRoot(override) error: %v", err)
	}
	if got != fake {
		t.Errorf("ResolveRoot(override) = %q, want %q", got, fake)
	}

	t.Setenv("HOMELAB_REPO_ROOT", fake)
	got, err = ResolveRoot("")
	if err != nil {
		t.Fatalf("ResolveRoot(env) error: %v", err)
	}
	if got != fake {
		t.Errorf("ResolveRoot(env) = %q, want %q", got, fake)
	}

	t.Setenv("HOMELAB_REPO_ROOT", "")
	t.Chdir(nested)
	got, err = ResolveRoot("")
	if err != nil {
		t.Fatalf("ResolveRoot(cwd walk) error: %v", err)
	}
	// Resolve symlinks on macOS (/var -> /private/var).
	wantEval, _ := filepath.EvalSymlinks(fake)
	gotEval, _ := filepath.EvalSymlinks(got)
	if gotEval != wantEval {
		t.Errorf("ResolveRoot(cwd walk) = %q, want %q", gotEval, wantEval)
	}
}

func TestResolveRootErrorsOnInvalidDir(t *testing.T) {
	empty := t.TempDir()
	if _, err := ResolveRoot(empty); err == nil {
		t.Fatalf("ResolveRoot(empty) succeeded, want error")
	}
	t.Setenv("HOMELAB_REPO_ROOT", empty)
	if _, err := ResolveRoot(""); err == nil {
		t.Fatalf("ResolveRoot(invalid env) succeeded, want error")
	}
}

func TestResolveCAFilePrecedence(t *testing.T) {
	fake := createFakeRepo(t)
	t.Setenv("HOMELAB_CA_FILE", "/env/ca.crt")

	if got, err := ResolveCAFile(fake, "", true); err != nil || got != "" {
		t.Errorf("explicit empty flag = (%q, %v), want (\"\", nil)", got, err)
	}
	if got, err := ResolveCAFile(fake, "/flag/ca.crt", true); err != nil || got != "/flag/ca.crt" {
		t.Errorf("explicit flag = (%q, %v), want (/flag/ca.crt, nil)", got, err)
	}
	if got, err := ResolveCAFile(fake, "", false); err != nil || got != "/env/ca.crt" {
		t.Errorf("env fallback = (%q, %v), want (/env/ca.crt, nil)", got, err)
	}
}

func TestResolveOptionalCAFileRejectsBadExplicitRoot(t *testing.T) {
	if _, _, err := ResolveOptionalCAFile(t.TempDir()); err == nil {
		t.Fatalf("ResolveOptionalCAFile(invalid explicit root) succeeded, want error")
	}
}

func TestNewHTTPClientTrustsCustomCA(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	caPath := filepath.Join(t.TempDir(), "ca.crt")
	pemBytes := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: srv.Certificate().Raw})
	if err := os.WriteFile(caPath, pemBytes, 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}

	client, err := NewHTTPClient(caPath, 5*time.Second)
	if err != nil {
		t.Fatalf("NewHTTPClient: %v", err)
	}
	resp, err := client.Get(srv.URL)
	if err != nil {
		t.Fatalf("GET with custom CA: %v", err)
	}
	resp.Body.Close()

	bad := filepath.Join(t.TempDir(), "bad.crt")
	if err := os.WriteFile(bad, []byte("not a cert"), 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	if _, err := NewHTTPClient(bad, 5*time.Second); err == nil {
		t.Fatalf("NewHTTPClient(bad) succeeded, want error")
	}
}

func TestDecryptSOPSJSON(t *testing.T) {
	binDir := t.TempDir()
	sopsBin := filepath.Join(binDir, "sops")
	script := `#!/bin/sh
if [ "$4" = "fail" ]; then
  echo "sops decrypt failed" >&2
  exit 1
fi
printf '{"role_id":"r1","secret_id":"s1"}'
`
	if err := os.WriteFile(sopsBin, []byte(script), 0o700); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	t.Setenv("PATH", binDir+string(os.PathListSeparator)+os.Getenv("PATH"))

	sopsFile := filepath.Join(t.TempDir(), "secret.sops.yaml")
	if err := os.WriteFile(sopsFile, []byte("enc"), 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}

	var got map[string]string
	if err := DecryptSOPSJSON(t.Context(), sopsFile, &got); err != nil {
		t.Fatalf("DecryptSOPSJSON: %v", err)
	}
	if got["role_id"] != "r1" || got["secret_id"] != "s1" {
		t.Errorf("got = %v, want role_id=r1 secret_id=s1", got)
	}

	if err := DecryptSOPSJSON(t.Context(), filepath.Join(t.TempDir(), "missing.yaml"), &got); err == nil {
		t.Errorf("expected error for missing file")
	}
}

func TestSanitizeOverlappingSecrets(t *testing.T) {
	got := Sanitize("token abcdef and abc and p@ss", "abc", "", "abcdef", "p@ss")
	want := "token [REDACTED] and [REDACTED] and [REDACTED]"
	if got != want {
		t.Errorf("Sanitize() = %q, want %q", got, want)
	}
}

func TestTruncateUTF8(t *testing.T) {
	// 'é' is 2 bytes; cutting at 3 bytes must not leave an invalid trailing byte.
	s := "abécd"
	got := TruncateUTF8(s, 3)
	if got != "ab" || !strings.HasPrefix(s, got) {
		t.Errorf("TruncateUTF8(%q, 3) = %q, want %q", s, got, "ab")
	}
}
