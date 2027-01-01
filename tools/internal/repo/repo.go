// Package repo provides homelab repository root discovery, TLS CA loading,
// SOPS JSON decryption, and secret-safe error sanitization.
package repo

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const (
	// AppRoleRelPath is the repository-relative path to the SOPS-encrypted
	// OpenBao cluster AppRole credentials.
	AppRoleRelPath = "openbao/secrets/cluster_approle.sops.yaml"

	// StateBackendRelPath is the repository-relative path to the SOPS-encrypted
	// OpenTofu OCI remote state backend configuration.
	StateBackendRelPath = "opentofu/state-backend.sops.yaml"

	// RootCARelPath is the repository-relative path to the homelab root CA PEM.
	RootCARelPath = "ca-cert/root/ca.crt"
)

// ResolveRoot locates the homelab repository root from override, the
// HOMELAB_REPO_ROOT environment variable, or an upward search from cwd.
func ResolveRoot(override string) (string, error) {
	if candidate := strings.TrimSpace(override); candidate != "" {
		abs, err := filepath.Abs(candidate)
		if err != nil {
			return "", fmt.Errorf("resolving --repo-root %q: %w", candidate, err)
		}
		if !isRepoRoot(abs) {
			return "", fmt.Errorf("%q is not a homelab repository root (missing %s or %s)", abs, AppRoleRelPath, StateBackendRelPath)
		}
		return abs, nil
	}

	if envRoot := strings.TrimSpace(os.Getenv("HOMELAB_REPO_ROOT")); envRoot != "" {
		abs, err := filepath.Abs(envRoot)
		if err != nil {
			return "", fmt.Errorf("resolving HOMELAB_REPO_ROOT %q: %w", envRoot, err)
		}
		if !isRepoRoot(abs) {
			return "", fmt.Errorf("HOMELAB_REPO_ROOT %q is not a homelab repository root (missing %s or %s)", abs, AppRoleRelPath, StateBackendRelPath)
		}
		return abs, nil
	}

	cwd, err := os.Getwd()
	if err != nil {
		return "", fmt.Errorf("getting working directory: %w", err)
	}
	return FindRootFrom(cwd)
}

// FindRootFrom walks upward from startDir until it finds the homelab repository root.
func FindRootFrom(startDir string) (string, error) {
	dir, err := filepath.Abs(startDir)
	if err != nil {
		return "", fmt.Errorf("resolving directory %q: %w", startDir, err)
	}
	for {
		if isRepoRoot(dir) {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return "", fmt.Errorf("could not locate homelab repository root from %q (set --repo-root or HOMELAB_REPO_ROOT)", startDir)
		}
		dir = parent
	}
}

func isRepoRoot(dir string) bool {
	return fileExists(filepath.Join(dir, AppRoleRelPath)) &&
		fileExists(filepath.Join(dir, StateBackendRelPath))
}

func fileExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}

// DefaultCAFile returns the homelab root CA file path under repoRoot when it
// exists, or an empty string otherwise.
func DefaultCAFile(repoRoot string) string {
	if repoRoot == "" {
		return ""
	}
	candidate := filepath.Join(repoRoot, RootCARelPath)
	if fileExists(candidate) {
		return candidate
	}
	return ""
}

// LoadCertPool returns a copy of the system cert pool augmented with caFile
// when non-empty.
func LoadCertPool(caFile string) (*x509.CertPool, error) {
	pool, err := x509.SystemCertPool()
	if err != nil || pool == nil {
		pool = x509.NewCertPool()
	}
	if strings.TrimSpace(caFile) == "" {
		return pool, nil
	}
	pemBytes, err := os.ReadFile(caFile)
	if err != nil {
		return nil, fmt.Errorf("reading CA certificate %s: %w", caFile, err)
	}
	if !pool.AppendCertsFromPEM(pemBytes) {
		return nil, fmt.Errorf("no valid PEM certificates found in %s", caFile)
	}
	return pool, nil
}

// NewHTTPClient creates an HTTP client trusting the system pool plus caFile
// when non-empty.
func NewHTTPClient(caFile string, timeout time.Duration) (*http.Client, error) {
	pool, err := LoadCertPool(caFile)
	if err != nil {
		return nil, err
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = &tls.Config{
		MinVersion: tls.VersionTLS12,
		RootCAs:    pool,
	}
	return &http.Client{
		Timeout:   timeout,
		Transport: transport,
	}, nil
}

// DecryptSOPSJSON decrypts a SOPS file in memory via 'sops -d --output-type json'
// and unmarshals the JSON payload into dst without echoing plaintext on error.
func DecryptSOPSJSON(ctx context.Context, path string, dst any) error {
	if !fileExists(path) {
		return fmt.Errorf("missing encrypted SOPS file: %s", path)
	}
	cmd := exec.CommandContext(ctx, "sops", "-d", "--output-type", "json", path)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(stderr.String())
		if detail == "" {
			detail = err.Error()
		}
		return fmt.Errorf("decrypting %s with sops: %s", path, detail)
	}
	raw := stdout.Bytes()
	defer clear(raw)

	if err := json.Unmarshal(raw, dst); err != nil {
		return fmt.Errorf("decoding decrypted JSON from %s: %w", path, errors.New(err.Error()))
	}
	return nil
}

// Sanitize scrubs every non-empty secret value from msg.
func Sanitize(msg string, secrets ...string) string {
	out := msg
	for _, s := range secrets {
		if s != "" {
			out = strings.ReplaceAll(out, s, "[REDACTED]")
		}
	}
	return out
}
