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
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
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
	// KubeOCILANEndpoint is the LAN IPv6 API endpoint for kube-oci when
	// Tailscale VIP access is unavailable.
	KubeOCILANEndpoint = "https://[fd0d:5283:9200:ca01::12]:6443"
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
		tempParent: PreferredTempParent,
	}
}

// PreferredTempParent returns /dev/shm when available and writable (Linux RAM
// tmpfs), or "" to fall back to the OS default temp directory.
func PreferredTempParent() string {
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
	if opts.Cluster == "" {
		opts.Cluster = DefaultCluster
	}
	if opts.TTL == "" {
		opts.TTL = DefaultTTL
	}
	if opts.User == "" {
		opts.User = DefaultUser
	}
	if opts.LAN && opts.Cluster != "kube-oci" {
		return fmt.Errorf("--lan is only supported with --cluster kube-oci (got %q)", opts.Cluster)
	}

	if !opts.ForceMint && opts.Cluster == DefaultCluster {
		if existing := strings.TrimSpace(os.Getenv("KUBECONFIG")); existing != "" {
			return fn(existing)
		}
	}

	tmpDir, err := os.MkdirTemp(p.tempParent(), "homelab-kubeconfig-")
	if err != nil {
		return fmt.Errorf("creating ephemeral kubeconfig directory: %w", err)
	}
	defer os.RemoveAll(tmpDir)

	if err := os.Chmod(tmpDir, 0o700); err != nil {
		return fmt.Errorf("securing ephemeral kubeconfig directory: %w", err)
	}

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
	defer clear(raw)

	if opts.LAN {
		rewritten, err := RewriteServerURL(raw, KubeOCILANEndpoint)
		if err != nil {
			return fmt.Errorf("rewriting %s API server for LAN: %w", opts.Cluster, err)
		}
		clear(raw)
		raw = rewritten
		defer clear(raw)
	}

	tenantPath := filepath.Join(tmpDir, opts.Cluster+".yaml")
	if err := os.WriteFile(tenantPath, raw, 0o600); err != nil {
		return fmt.Errorf("writing ephemeral %s kubeconfig: %w", opts.Cluster, err)
	}
	return fn(tenantPath)
}

// RunCommand executes argv with KUBECONFIG pointing at an ephemeral kubeconfig,
// forwarding SIGINT, SIGTERM, and SIGHUP and preserving the child exit code.
func RunCommand(ctx context.Context, opts Options, stdin io.Reader, stdout, stderr io.Writer, argv []string) error {
	if len(argv) == 0 {
		return fmt.Errorf("command after '--' is required")
	}
	if opts.Cluster == "" {
		opts.Cluster = DefaultCluster
	}
	if !opts.ForceMint && opts.Cluster == DefaultCluster && strings.TrimSpace(os.Getenv("KUBECONFIG")) != "" {
		binPath, err := exec.LookPath(argv[0])
		if err != nil {
			return fmt.Errorf("finding %s on PATH: %w", argv[0], err)
		}
		if err := unix.Exec(binPath, argv, os.Environ()); err != nil {
			return fmt.Errorf("executing %s: %w", argv[0], err)
		}
		return nil
	}

	return WithKubeconfig(ctx, opts, func(kcPath string) error {
		return runSubprocess(ctx, kcPath, stdin, stdout, stderr, argv)
	})
}

func runSubprocess(ctx context.Context, kcPath string, stdin io.Reader, stdout, stderr io.Writer, argv []string) error {
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	cmd.Stdin = stdin
	cmd.Stdout = stdout
	cmd.Stderr = stderr
	cmd.Env = omni.MergeEnv(os.Environ(), map[string]string{"KUBECONFIG": kcPath})

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("starting %s: %w", argv[0], err)
	}

	sigCh := make(chan os.Signal, 2)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(sigCh)

	waitCh := make(chan error, 1)
	go func() {
		waitCh <- cmd.Wait()
	}()

	var caught os.Signal
	var waitErr error
	select {
	case waitErr = <-waitCh:
	case sig := <-sigCh:
		caught = sig
		if cmd.Process != nil {
			_ = cmd.Process.Signal(syscall.SIGTERM)
		}
		select {
		case waitErr = <-waitCh:
		case <-time.After(5 * time.Second):
			if cmd.Process != nil {
				_ = cmd.Process.Kill()
			}
			waitErr = <-waitCh
		}
	}

	if caught != nil {
		if s, ok := caught.(syscall.Signal); ok {
			return &cli.ExitError{Code: 128 + int(s)}
		}
		return &cli.ExitError{Code: 130}
	}
	if waitErr != nil {
		var exitErr *exec.ExitError
		if errors.As(waitErr, &exitErr) {
			return &cli.ExitError{Code: exitErr.ExitCode()}
		}
		return waitErr
	}
	return nil
}

// ReadSecretKey reads and base64-decodes key from namespace/secretName via
// kubectl without printing secret material in errors.
func ReadSecretKey(ctx context.Context, kubeconfigPath, namespace, secretName, key string) ([]byte, error) {
	args := make([]string, 0, 8)
	if kubeconfigPath != "" {
		args = append(args, "--kubeconfig", kubeconfigPath)
	}
	args = append(args, "-n", namespace, "get", "secret", secretName, "-o", "json")

	cmd := exec.CommandContext(ctx, "kubectl", args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(stderr.String())
		if detail == "" {
			detail = err.Error()
		}
		return nil, fmt.Errorf("kubectl failed reading %s/%s: %s", namespace, secretName, detail)
	}

	var secret struct {
		Data map[string]string `json:"data"`
	}
	rawJSON := stdout.Bytes()
	defer clear(rawJSON)
	if err := json.Unmarshal(rawJSON, &secret); err != nil {
		return nil, fmt.Errorf("decoding Secret %s/%s JSON: %w", namespace, secretName, err)
	}
	encoded, ok := secret.Data[key]
	if !ok || strings.TrimSpace(encoded) == "" {
		return nil, fmt.Errorf("Secret %s/%s has an empty or missing key %q", namespace, secretName, key)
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

// RewriteServerURL replaces the cluster server URL in a kubeconfig YAML document.
func RewriteServerURL(kubeconfig []byte, newServer string) ([]byte, error) {
	lines := strings.Split(string(kubeconfig), "\n")
	replaced := 0
	for i, line := range lines {
		trimmed := strings.TrimLeft(line, " \t")
		if strings.HasPrefix(trimmed, "server:") {
			indent := line[:len(line)-len(trimmed)]
			lines[i] = indent + "server: " + newServer
			replaced++
		}
	}
	if replaced == 0 {
		return nil, fmt.Errorf("kubeconfig contains no server field")
	}
	return []byte(strings.Join(lines, "\n")), nil
}
