// Package kube manages short-lived ephemeral kubeconfigs across kube-platform
// and Kamaji tenant clusters (kube-internal, kube-dmz, kube-oci) and reads
// Kubernetes Secret values without logging secret material.
package kube

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/jackie/homelab/tools/internal/omni"
	"golang.org/x/sys/unix"
)

const (
	// DefaultCluster is the default Omni-managed platform cluster.
	DefaultCluster = "kube-platform"
	// DefaultTTL is the default Omni service-account kubeconfig TTL.
	DefaultTTL = "2m"
	// DefaultUser is the default Omni service-account subject name.
	DefaultUser = "bootstrap"

	kubeOCILANEndpoint = "https://[fd0d:5283:9200:ca01::12]:6443"
)

type tenantSecret struct {
	Namespace  string
	SecretName string
	Key        string
}

var kamajiTenants = map[string]tenantSecret{
	"kube-internal": {
		Namespace:  "tenant-internal",
		SecretName: "kube-internal-admin-kubeconfig",
		Key:        "admin.conf",
	},
	"kube-dmz": {
		Namespace:  "tenant-dmz",
		SecretName: "kube-dmz-admin-kubeconfig",
		Key:        "admin.conf",
	},
	"kube-oci": {
		Namespace:  "tenant-oci",
		SecretName: "kube-oci-admin-kubeconfig",
		Key:        "admin.conf",
	},
}

// Options configures ephemeral kubeconfig resolution.
type Options struct {
	Cluster   string
	TTL       string
	User      string
	RepoRoot  string
	LAN       bool
	ForceMint bool
}

// NormalizeAndValidate applies defaults and validates option combinations.
func (o *Options) NormalizeAndValidate() error {
	if o.Cluster == "" {
		o.Cluster = DefaultCluster
	}
	if o.TTL == "" {
		o.TTL = DefaultTTL
	}
	if o.User == "" {
		o.User = DefaultUser
	}
	if o.LAN && o.Cluster != "kube-oci" {
		return fmt.Errorf("--lan is only supported with --cluster kube-oci (got %q)", o.Cluster)
	}
	return nil
}

// ShouldReuseAmbient reports whether WithKubeconfig will reuse the caller's
// ambient KUBECONFIG environment variable for these normalized options.
func (o Options) ShouldReuseAmbient() bool {
	return !o.ForceMint && o.Cluster == DefaultCluster && strings.TrimSpace(os.Getenv("KUBECONFIG")) != ""
}

type provider struct {
	mintPlatform func(ctx context.Context, dest, cluster, user, ttl string) error
	readSecret   func(ctx context.Context, kubeconfig, namespace, secretName, key string) ([]byte, error)
	tempParent   func() string
}

func defaultProvider(repoRoot string) provider {
	omniOpts := omni.OptionsFromEnv(repoRoot)
	return provider{
		mintPlatform: func(ctx context.Context, dest, cluster, user, ttl string) error {
			return omni.MintKubeconfig(ctx, omniOpts, dest, cluster, user, ttl)
		},
		readSecret: ReadSecretKey,
		tempParent: preferredTempParent,
	}
}

func preferredTempParent() string {
	info, err := os.Stat("/dev/shm")
	if err != nil || !info.IsDir() {
		return ""
	}
	if unix.Access("/dev/shm", unix.W_OK) != nil {
		return ""
	}
	return "/dev/shm"
}

// WithKubeconfig acquires an ephemeral kubeconfig (or reuses ambient KUBECONFIG
// for kube-platform unless ForceMint is set), invokes fn with its path, and
// guarantees cleanup of temporary files.
func WithKubeconfig(ctx context.Context, opts Options, fn func(kubeconfigPath string) error) error {
	return withKubeconfig(ctx, opts, defaultProvider(opts.RepoRoot), fn)
}

func withKubeconfig(ctx context.Context, opts Options, p provider, fn func(kubeconfigPath string) error) error {
	if err := opts.NormalizeAndValidate(); err != nil {
		return err
	}
	if opts.ShouldReuseAmbient() {
		return fn(strings.TrimSpace(os.Getenv("KUBECONFIG")))
	}

	tmpDir, err := os.MkdirTemp(p.tempParent(), "homelab-kubeconfig-")
	if err != nil {
		return fmt.Errorf("creating ephemeral kubeconfig directory: %w", err)
	}
	defer os.RemoveAll(tmpDir)

	tenant, isTenant := kamajiTenants[opts.Cluster]
	if !isTenant {
		kcPath := filepath.Join(tmpDir, "kubeconfig")
		if err := p.mintPlatform(ctx, kcPath, opts.Cluster, opts.User, opts.TTL); err != nil {
			return err
		}
		return fn(kcPath)
	}

	platformPath := filepath.Join(tmpDir, "platform.yaml")
	if err := p.mintPlatform(ctx, platformPath, DefaultCluster, opts.User, "2m"); err != nil {
		return err
	}
	raw, err := p.readSecret(ctx, platformPath, tenant.Namespace, tenant.SecretName, tenant.Key)
	_ = os.Remove(platformPath)
	if err != nil {
		return fmt.Errorf("extracting %s kubeconfig from %s/%s: %w", opts.Cluster, tenant.Namespace, tenant.SecretName, err)
	}
	defer func() {
		clear(raw)
	}()

	if opts.LAN {
		rewritten, err := rewriteServerURL(raw, kubeOCILANEndpoint)
		if err != nil {
			return fmt.Errorf("rewriting %s API server for LAN: %w", opts.Cluster, err)
		}
		clear(raw)
		raw = rewritten
	}

	tenantPath := filepath.Join(tmpDir, opts.Cluster+".yaml")
	if err := os.WriteFile(tenantPath, raw, 0o600); err != nil {
		return fmt.Errorf("writing ephemeral %s kubeconfig: %w", opts.Cluster, err)
	}
	return fn(tenantPath)
}

// ReadClusterSecretKey resolves a kubeconfig via WithKubeconfig, reads and
// base64-decodes namespace/secretName[key], and returns the trimmed string
// while zeroing intermediate byte buffers.
func ReadClusterSecretKey(ctx context.Context, opts Options, namespace, secretName, key string) (string, error) {
	var raw []byte
	err := WithKubeconfig(ctx, opts, func(kcPath string) error {
		var readErr error
		raw, readErr = ReadSecretKey(ctx, kcPath, namespace, secretName, key)
		return readErr
	})
	if err != nil {
		return "", err
	}
	defer clear(raw)
	return strings.TrimRight(string(raw), "\r\n"), nil
}

// ReadSecretKey reads and base64-decodes key from namespace/secretName via
// kubectl without printing secret material in errors.
func ReadSecretKey(ctx context.Context, kubeconfigPath, namespace, secretName, key string) ([]byte, error) {
	var args []string
	if kubeconfigPath != "" {
		args = append(args, "--kubeconfig", kubeconfigPath)
	}
	args = append(args, "-n", namespace, "get", "secret", secretName, "-o", "json")

	cmd := exec.CommandContext(ctx, "kubectl", args...)
	var stdout, stderr bytes.Buffer
	defer func() {
		clear(stdout.Bytes())
	}()
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(stderr.String())
		if detail != "" {
			return nil, fmt.Errorf("kubectl failed reading %s/%s: %s: %w", namespace, secretName, detail, err)
		}
		return nil, fmt.Errorf("kubectl failed reading %s/%s: %w", namespace, secretName, err)
	}

	var secret struct {
		Data map[string]string `json:"data"`
	}
	if err := json.Unmarshal(stdout.Bytes(), &secret); err != nil {
		return nil, fmt.Errorf("decoding secret %s/%s JSON: %w", namespace, secretName, err)
	}
	encoded, ok := secret.Data[key]
	if !ok || strings.TrimSpace(encoded) == "" {
		return nil, fmt.Errorf("secret %s/%s has an empty or missing key %q", namespace, secretName, key)
	}
	decoded, err := base64.StdEncoding.DecodeString(strings.TrimSpace(encoded))
	if err != nil {
		return nil, fmt.Errorf("base64-decoding key %q from %s/%s: %w", key, namespace, secretName, err)
	}
	if len(bytes.TrimSpace(decoded)) == 0 {
		clear(decoded)
		return nil, fmt.Errorf("decoded key %q in %s/%s is empty", key, namespace, secretName)
	}
	return decoded, nil
}

// rewriteServerURL replaces the cluster server URL in a kubeconfig YAML
// document in-place over []byte without copying private keys into Go strings.
func rewriteServerURL(kubeconfig []byte, newServer string) ([]byte, error) {
	lines := bytes.Split(kubeconfig, []byte("\n"))
	replaced := 0
	prefix := []byte("server:")
	serverBytes := []byte(newServer)

	for i, line := range lines {
		hasCR := bytes.HasSuffix(line, []byte("\r"))
		clean := bytes.TrimSuffix(line, []byte("\r"))
		trimmed := bytes.TrimLeft(clean, " \t")
		if rest, ok := bytes.CutPrefix(trimmed, prefix); ok && (len(rest) == 0 || rest[0] == ' ' || rest[0] == '\t') {
			indent := clean[:len(clean)-len(trimmed)]
			var rebuilt bytes.Buffer
			rebuilt.Write(indent)
			rebuilt.WriteString("server: ")
			rebuilt.Write(serverBytes)
			if hasCR {
				rebuilt.WriteByte('\r')
			}
			lines[i] = rebuilt.Bytes()
			replaced++
		}
	}
	if replaced == 0 {
		return nil, errors.New("kubeconfig contains no server field")
	}
	return bytes.Join(lines, []byte("\n")), nil
}
