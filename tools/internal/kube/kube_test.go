package kube

import (
	"context"
	"encoding/base64"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestRewriteServerURL(t *testing.T) {
	input := "apiVersion: v1\r\nclusters:\r\n- cluster:\r\n    server:foo: keep\r\n    server: https://[fd7a:115c:a1e0::1234]:6443\r\n  name: kube-oci\r\n"
	got, err := rewriteServerURL([]byte(input), kubeOCILANEndpoint)
	if err != nil {
		t.Fatalf("rewriteServerURL: %v", err)
	}
	want := strings.Replace(input, "https://[fd7a:115c:a1e0::1234]:6443", kubeOCILANEndpoint, 1)
	if diff := cmp.Diff(want, string(got)); diff != "" {
		t.Errorf("rewriteServerURL mismatch (-want +got):\n%s", diff)
	}
}

func TestRewriteServerURLMissingField(t *testing.T) {
	if _, err := rewriteServerURL([]byte("apiVersion: v1\nserver:other: val\n"), kubeOCILANEndpoint); err == nil {
		t.Fatalf("rewriteServerURL succeeded without valid server field, want error")
	}
}

func TestWithKubeconfigTenantExtractionAndCleanup(t *testing.T) {
	t.Setenv("KUBECONFIG", "")
	tmpRoot := t.TempDir()

	var capturedDir string
	var platformPathSeen string
	var tenantPathSeen string

	p := provider{
		tempParent: func() string { return tmpRoot },
		mintPlatform: func(_ context.Context, dest, cluster, user, ttl string) error {
			if cluster != DefaultCluster || user != "ops" || ttl != "2m" {
				t.Errorf("unexpected mintPlatform args: cluster=%q user=%q ttl=%q", cluster, user, ttl)
			}
			platformPathSeen = dest
			return os.WriteFile(dest, []byte("platform-kc"), 0o600)
		},
		readSecret: func(_ context.Context, kubeconfig, ns, name, key string) ([]byte, error) {
			if kubeconfig != platformPathSeen {
				t.Errorf("readSecret kubeconfig = %q, want %q", kubeconfig, platformPathSeen)
			}
			if ns != "tenant-oci" || name != "kube-oci-admin-kubeconfig" || key != "admin.conf" {
				t.Errorf("unexpected secret target: %s/%s[%s]", ns, name, key)
			}
			return []byte("clusters:\n- cluster:\n    server: https://[fd7a::1]:6443\n"), nil
		},
	}

	err := withKubeconfig(t.Context(), Options{
		Cluster: "kube-oci",
		User:    "ops",
		TTL:     "10m",
		LAN:     true,
	}, p, func(kcPath string) error {
		tenantPathSeen = kcPath
		capturedDir = filepath.Dir(kcPath)

		if _, err := os.Stat(platformPathSeen); !errors.Is(err, os.ErrNotExist) {
			t.Errorf("expected intermediate platform kubeconfig to be removed")
		}
		dirInfo, err := os.Stat(capturedDir)
		if err != nil {
			t.Fatalf("Stat(dir): %v", err)
		}
		if dirInfo.Mode().Perm() != 0o700 {
			t.Errorf("temp dir mode = %o, want 0700", dirInfo.Mode().Perm())
		}
		fileInfo, err := os.Stat(kcPath)
		if err != nil {
			t.Fatalf("Stat(file): %v", err)
		}
		if fileInfo.Mode().Perm() != 0o600 {
			t.Errorf("kubeconfig file mode = %o, want 0600", fileInfo.Mode().Perm())
		}
		raw, err := os.ReadFile(kcPath)
		if err != nil {
			t.Fatalf("ReadFile: %v", err)
		}
		if !strings.Contains(string(raw), "server: "+kubeOCILANEndpoint) {
			t.Errorf("tenant kubeconfig did not rewrite LAN server: %s", raw)
		}
		return nil
	})
	if err != nil {
		t.Fatalf("withKubeconfig: %v", err)
	}
	if _, err := os.Stat(tenantPathSeen); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("expected ephemeral kubeconfig file %s to be deleted", tenantPathSeen)
	}
	if _, err := os.Stat(capturedDir); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("expected ephemeral kubeconfig dir %s to be deleted", capturedDir)
	}
}

func TestWithKubeconfigRejectsLANEvenWithAmbientKubeconfig(t *testing.T) {
	t.Setenv("KUBECONFIG", "/tmp/existing-kc")
	if err := withKubeconfig(t.Context(), Options{Cluster: DefaultCluster, LAN: true}, provider{}, func(string) error { return nil }); err == nil {
		t.Fatalf("expected error when --lan is passed for kube-platform")
	}
}

func TestWithKubeconfigForceMintIgnoresAmbientAndCleansUpOnError(t *testing.T) {
	t.Setenv("KUBECONFIG", "/tmp/existing-kc")
	tmpRoot := t.TempDir()
	var mintedDir string
	p := provider{
		tempParent: func() string { return tmpRoot },
		mintPlatform: func(_ context.Context, dest, _, _, _ string) error {
			mintedDir = filepath.Dir(dest)
			return os.WriteFile(dest, []byte("minted"), 0o600)
		},
	}

	err := withKubeconfig(t.Context(), Options{Cluster: DefaultCluster, ForceMint: true}, p, func(kcPath string) error {
		if kcPath == "/tmp/existing-kc" {
			t.Errorf("ForceMint reused ambient KUBECONFIG")
		}
		return errors.New("boom")
	})
	if err == nil || !strings.Contains(err.Error(), "boom") {
		t.Fatalf("err = %v, want boom", err)
	}
	if _, statErr := os.Stat(mintedDir); !errors.Is(statErr, os.ErrNotExist) {
		t.Errorf("expected minted dir %s to be removed after callback error", mintedDir)
	}
}

func TestReadSecretKey(t *testing.T) {
	binDir := t.TempDir()
	encoded := base64.StdEncoding.EncodeToString([]byte("secret-value\n"))
	script := `#!/bin/sh
if [ "$7" = "missing-secret" ]; then
  echo "not found" >&2
  exit 1
fi
printf '{"data":{"admin.conf":"` + encoded + `"}}'
`
	if err := os.WriteFile(filepath.Join(binDir, "kubectl"), []byte(script), 0o700); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	t.Setenv("PATH", binDir+string(os.PathListSeparator)+os.Getenv("PATH"))

	got, err := ReadSecretKey(t.Context(), "/tmp/kc", "tenant-internal", "kube-internal-admin-kubeconfig", "admin.conf")
	if err != nil {
		t.Fatalf("ReadSecretKey: %v", err)
	}
	if string(got) != "secret-value\n" {
		t.Errorf("got %q, want secret-value\\n", got)
	}

	if _, err := ReadSecretKey(t.Context(), "/tmp/kc", "ns", "kube-internal-admin-kubeconfig", "missing-key"); err == nil {
		t.Errorf("expected error for missing key")
	}
	if _, err := ReadSecretKey(t.Context(), "/tmp/kc", "ns", "missing-secret", "admin.conf"); err == nil {
		t.Errorf("expected error when kubectl fails")
	}
}
