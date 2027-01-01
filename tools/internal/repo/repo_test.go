package repo

import (
	"os"
	"path/filepath"
	"testing"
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

func TestResolveRootOverrideAndEnv(t *testing.T) {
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

	got, err = FindRootFrom(nested)
	if err != nil {
		t.Fatalf("FindRootFrom(nested) error: %v", err)
	}
	if got != fake {
		t.Errorf("FindRootFrom(nested) = %q, want %q", got, fake)
	}
}

func TestResolveRootErrorsOnInvalidDir(t *testing.T) {
	empty := t.TempDir()
	if _, err := ResolveRoot(empty); err == nil {
		t.Fatalf("ResolveRoot(empty) succeeded, want error")
	}
	if _, err := FindRootFrom(empty); err == nil {
		t.Fatalf("FindRootFrom(empty) succeeded, want error")
	}
}

func TestSanitize(t *testing.T) {
	got := Sanitize("request failed with token s3cr3t and pass p@ss", "s3cr3t", "", "p@ss")
	want := "request failed with token [REDACTED] and pass [REDACTED]"
	if got != want {
		t.Errorf("Sanitize() = %q, want %q", got, want)
	}
}

func TestLoadCertPoolInvalidFile(t *testing.T) {
	bad := filepath.Join(t.TempDir(), "bad.crt")
	if err := os.WriteFile(bad, []byte("not a cert"), 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	if _, err := LoadCertPool(bad); err == nil {
		t.Fatalf("LoadCertPool(bad) succeeded, want error")
	}
}
