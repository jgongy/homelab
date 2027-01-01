// Package repo provides homelab repository root discovery, TLS CA loading,
// SOPS JSON decryption, and secret-safe error sanitization.
package repo

import (
	"bytes"
	"cmp"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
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
		return validateRoot("--repo-root", candidate)
	}
	if envRoot := strings.TrimSpace(os.Getenv("HOMELAB_REPO_ROOT")); envRoot != "" {
		return validateRoot("HOMELAB_REPO_ROOT", envRoot)
	}
	cwd, err := os.Getwd()
	if err != nil {
		return "", fmt.Errorf("getting working directory: %w", err)
	}
	return findRootFrom(cwd)
}

func validateRoot(source, candidate string) (string, error) {
	abs, err := filepath.Abs(candidate)
	if err != nil {
		return "", fmt.Errorf("resolving %s %q: %w", source, candidate, err)
	}
	if !isRepoRoot(abs) {
		return "", fmt.Errorf("%s %q is not a homelab repository root (missing %s or %s)", source, abs, AppRoleRelPath, StateBackendRelPath)
	}
	return abs, nil
}

func findRootFrom(startDir string) (string, error) {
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

// ResolveCAFile resolves a CA bundle path using precedence:
// explicit --ca-file flag (including "" to force system CAs), HOMELAB_CA_FILE,
// then <repo-root>/ca-cert/root/ca.crt.
func ResolveCAFile(repoRoot, flagVal string, flagSet bool) (string, error) {
	if flagSet {
		return strings.TrimSpace(flagVal), nil
	}
	if envCA, ok := os.LookupEnv("HOMELAB_CA_FILE"); ok {
		return strings.TrimSpace(envCA), nil
	}
	root, err := ResolveRoot(repoRoot)
	if err != nil {
		return "", fmt.Errorf("resolving default CA file: %w (or pass --ca-file)", err)
	}
	return filepath.Join(root, RootCARelPath), nil
}

// ResolveOptionalCAFile resolves an optional homelab CA file for services that
// may run outside the repository (e.g., with VAULT_TOKEN). An explicit
// --repo-root is always validated; auto-discovery failures are ignored.
func ResolveOptionalCAFile(repoRoot string) (caFile, resolvedRoot string, err error) {
	if repoRoot != "" {
		root, err := ResolveRoot(repoRoot)
		if err != nil {
			return "", "", err
		}
		resolvedRoot = root
	} else if root, findErr := ResolveRoot(""); findErr == nil {
		resolvedRoot = root
	}
	if envCA, ok := os.LookupEnv("HOMELAB_CA_FILE"); ok {
		return strings.TrimSpace(envCA), resolvedRoot, nil
	}
	return DefaultCAFile(resolvedRoot), resolvedRoot, nil
}

func loadCertPool(caFile string) (*x509.CertPool, error) {
	pool, err := x509.SystemCertPool()
	if err != nil {
		return nil, fmt.Errorf("loading system cert pool: %w", err)
	}
	if pool == nil {
		pool = x509.NewCertPool()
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

// NewHTTPClient creates an HTTP client using native OS trust verification,
// augmented with caFile when non-empty.
func NewHTTPClient(caFile string, timeout time.Duration) (*http.Client, error) {
	var pool *x509.CertPool
	if trimmed := strings.TrimSpace(caFile); trimmed != "" {
		var err error
		pool, err = loadCertPool(trimmed)
		if err != nil {
			return nil, err
		}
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
	defer func() {
		clear(stdout.Bytes())
	}()
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(stderr.String())
		if detail != "" {
			return fmt.Errorf("decrypting %s with sops: %s: %w", path, detail, err)
		}
		return fmt.Errorf("decrypting %s with sops: %w", path, err)
	}
	if err := json.Unmarshal(stdout.Bytes(), dst); err != nil {
		return fmt.Errorf("decoding decrypted JSON from %s: %w", path, err)
	}
	return nil
}

// Sanitize scrubs every non-empty secret value from msg using longest-first
// single-pass replacement so overlapping secrets cannot partially leak.
func Sanitize(msg string, secrets ...string) string {
	var nonEmpty []string
	for _, s := range secrets {
		if s != "" {
			nonEmpty = append(nonEmpty, s)
		}
	}
	if len(nonEmpty) == 0 {
		return msg
	}
	slices.SortFunc(nonEmpty, func(a, b string) int {
		return cmp.Compare(len(b), len(a))
	})
	pairs := make([]string, 0, len(nonEmpty)*2)
	for _, s := range nonEmpty {
		pairs = append(pairs, s, "[REDACTED]")
	}
	return strings.NewReplacer(pairs...).Replace(msg)
}

// TruncateUTF8 trims s to at most maxBytes without splitting a multi-byte UTF-8 rune.
func TruncateUTF8(s string, maxBytes int) string {
	if maxBytes <= 0 || len(s) <= maxBytes {
		return s
	}
	cut := maxBytes
	for cut > 0 && !utf8.RuneStart(s[cut]) {
		cut--
	}
	return s[:cut]
}
