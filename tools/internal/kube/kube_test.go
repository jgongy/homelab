package kube

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestRewriteServerURL(t *testing.T) {
	input := `apiVersion: v1
clusters:
- cluster:
    certificate-authority-data: AAAA
    server: https://[fd7a:115c:a1e0::1234]:6443
  name: kube-oci
`
	got, err := RewriteServerURL([]byte(input), KubeOCILANEndpoint)
	if err != nil {
		t.Fatalf("RewriteServerURL: %v", err)
	}
	want := strings.Replace(input, "https://[fd7a:115c:a1e0::1234]:6443", KubeOCILANEndpoint, 1)
	if diff := cmp.Diff(want, string(got)); diff != "" {
		t.Errorf("RewriteServerURL mismatch (-want +got):\n%s", diff)
	}
}

func TestRewriteServerURLMissingField(t *testing.T) {
	if _, err := RewriteServerURL([]byte("apiVersion: v1\n"), KubeOCILANEndpoint); err == nil {
		t.Fatalf("RewriteServerURL succeeded without server field, want error")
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

	err := withKubeconfig(context.Background(), Options{
		Cluster: "kube-oci",
		User:    "ops",
		TTL:     "10m",
		LAN:     true,
	}, p, func(kcPath string) error {
		tenantPathSeen = kcPath
		capturedDir = filepath.Dir(kcPath)

		// Intermediate platform kubeconfig must already be deleted.
		if _, err := os.Stat(platformPathSeen); !os.IsNotExist(err) {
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
		if !strings.Contains(string(raw), "server: "+KubeOCILANEndpoint) {
			t.Errorf("tenant kubeconfig did not rewrite LAN server: %s", raw)
		}
		return nil
	})
	if err != nil {
		t.Fatalf("withKubeconfig: %v", err)
	}
	if _, err := os.Stat(tenantPathSeen); !os.IsNotExist(err) {
		t.Errorf("expected ephemeral kubeconfig file %s to be deleted", tenantPathSeen)
	}
	if _, err := os.Stat(capturedDir); !os.IsNotExist(err) {
		t.Errorf("expected ephemeral kubeconfig dir %s to be deleted", capturedDir)
	}
}

func TestWithKubeconfigRejectsLANForNonOCI(t *testing.T) {
	err := withKubeconfig(context.Background(), Options{
		Cluster: "kube-internal",
		LAN:     true,
	}, provider{}, func(string) error { return nil })
	if err == nil {
		t.Fatalf("expected error when --lan is passed for kube-internal")
	}
}

func TestWithKubeconfigReusesAmbientForPlatform(t *testing.T) {
	t.Setenv("KUBECONFIG", "/tmp/existing-kc")
	var got string
	err := withKubeconfig(context.Background(), Options{Cluster: DefaultCluster}, provider{}, func(p string) error {
		got = p
		return nil
	})
	if err != nil {
		t.Fatalf("withKubeconfig: %v", err)
	}
	if got != "/tmp/existing-kc" {
		t.Errorf("got %q, want /tmp/existing-kc", got)
	}
}
