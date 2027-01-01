// Package omni authenticates to Omni via short-lived service account keys
// stored in OpenBao and invokes omnictl without interactive browser auth.
package omni

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/openbao"
	"github.com/jackie/homelab/tools/internal/proc"
	"github.com/jackie/homelab/tools/internal/repo"
)

const (
	// DefaultKVMount is the OpenBao KV v2 mount storing Omni service accounts.
	DefaultKVMount = "infra"
	// DefaultSAPrefix is the KV path prefix under DefaultKVMount for Omni SAs.
	DefaultSAPrefix = "omni/sa"
	// DefaultSAName is the default Omni service account name.
	DefaultSAName = "ansible"
)

// ServiceAccount holds the Omni endpoint and service account key retrieved from OpenBao.
type ServiceAccount struct {
	Endpoint          string
	ServiceAccountKey string
}

// Options configures OpenBao lookup for Omni service account credentials.
type Options struct {
	OpenBaoAddr string
	KVMount     string
	SAPrefix    string
	SAName      string
	RepoRoot    string
	CAFile      string
	HTTPClient  *http.Client
}

// OptionsFromEnv populates Options from environment variables and defaults.
func OptionsFromEnv(repoRoot string) Options {
	return Options{
		OpenBaoAddr: proc.EnvOrDefault("OPENBAO_ADDR", openbao.DefaultAddr),
		KVMount:     proc.EnvOrDefault("OPENBAO_KV_MOUNT", DefaultKVMount),
		SAPrefix:    proc.EnvOrDefault("OPENBAO_SA_PREFIX", DefaultSAPrefix),
		SAName:      proc.EnvOrDefault("OMNI_SA_NAME", DefaultSAName),
		RepoRoot:    repoRoot,
	}
}

// FetchServiceAccount retrieves the Omni endpoint and service account key from
// OpenBao and revokes any temporary OpenBao token before returning.
func FetchServiceAccount(ctx context.Context, opts Options) (ServiceAccount, error) {
	if opts.OpenBaoAddr == "" {
		opts.OpenBaoAddr = openbao.DefaultAddr
	}
	kvMount := strings.Trim(opts.KVMount, "/")
	if kvMount == "" {
		kvMount = DefaultKVMount
	}
	saPrefix := strings.Trim(opts.SAPrefix, "/")
	if saPrefix == "" {
		saPrefix = DefaultSAPrefix
	}
	saName := strings.Trim(opts.SAName, "/")
	if saName == "" {
		saName = DefaultSAName
	}

	httpClient := opts.HTTPClient
	if httpClient == nil {
		caFile := opts.CAFile
		if caFile == "" {
			var resolvedRoot string
			var err error
			caFile, resolvedRoot, err = repo.ResolveOptionalCAFile(opts.RepoRoot)
			if err != nil {
				return ServiceAccount{}, err
			}
			opts.RepoRoot = resolvedRoot
		}
		var err error
		httpClient, err = repo.NewHTTPClient(caFile, 30*time.Second)
		if err != nil {
			return ServiceAccount{}, err
		}
	}

	client, err := openbao.NewClient(opts.OpenBaoAddr, httpClient)
	if err != nil {
		return ServiceAccount{}, err
	}

	var sa ServiceAccount
	secretPath := fmt.Sprintf("/v1/%s/data/%s/%s", kvMount, saPrefix, saName)
	err = client.WithToken(ctx, openbao.TokenSource{
		EnvRoleIDKey:      "OMNI_OPENBAO_ROLE_ID",
		EnvSecretIDKey:    "OMNI_OPENBAO_SECRET_ID",
		EnvAppRoleFileKey: "OMNI_OPENBAO_APPROLE_FILE",
		RepoRoot:          opts.RepoRoot,
	}, func(token string) error {
		var resp struct {
			Data struct {
				Data struct {
					Endpoint          string `json:"endpoint"`
					ServiceAccountKey string `json:"service_account_key"`
				} `json:"data"`
			} `json:"data"`
		}
		if err := client.Request(ctx, http.MethodGet, secretPath, token, nil, &resp); err != nil {
			return err
		}
		sa.Endpoint = resp.Data.Data.Endpoint
		sa.ServiceAccountKey = resp.Data.Data.ServiceAccountKey
		if sa.Endpoint == "" || sa.ServiceAccountKey == "" {
			return fmt.Errorf("OpenBao secret %s is missing endpoint or service_account_key", secretPath)
		}
		return nil
	})
	if err != nil {
		return ServiceAccount{}, err
	}
	return sa, nil
}

// Exec fetches Omni credentials from OpenBao and replaces the current process
// with omnictl using the injected OMNI_ENDPOINT and OMNI_SERVICE_ACCOUNT_KEY.
func Exec(ctx context.Context, opts Options, args []string) error {
	if _, err := exec.LookPath("omnictl"); err != nil {
		return fmt.Errorf("finding omnictl on PATH: %w", err)
	}
	sa, err := FetchServiceAccount(ctx, opts)
	if err != nil {
		return err
	}
	env := proc.MergeEnv(os.Environ(), map[string]string{
		"OMNI_ENDPOINT":            sa.Endpoint,
		"OMNI_SERVICE_ACCOUNT_KEY": sa.ServiceAccountKey,
	})
	return proc.Exec(append([]string{"omnictl"}, args...), env)
}

// MintKubeconfig writes a short-lived Omni service-account kubeconfig to dest
// (which should reside in a 0700 directory) with 0600 permissions without
// writing secret output to stdout.
func MintKubeconfig(ctx context.Context, opts Options, dest, cluster, user, ttl string) error {
	if _, err := exec.LookPath("omnictl"); err != nil {
		return fmt.Errorf("finding omnictl on PATH: %w", err)
	}
	sa, err := FetchServiceAccount(ctx, opts)
	if err != nil {
		return err
	}
	cmd := exec.CommandContext(ctx,
		"omnictl",
		"kubeconfig", dest,
		"-c", cluster,
		"--service-account",
		"--user", user,
		"--ttl", ttl,
		"--merge=false",
		"-f",
	)
	cmd.Env = proc.MergeEnv(os.Environ(), map[string]string{
		"OMNI_ENDPOINT":            sa.Endpoint,
		"OMNI_SERVICE_ACCOUNT_KEY": sa.ServiceAccountKey,
	})
	cmd.Stdout = io.Discard
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		_ = os.Remove(dest)
		detail := strings.TrimSpace(repo.Sanitize(stderr.String(), sa.ServiceAccountKey))
		if detail != "" {
			return fmt.Errorf("minting Omni kubeconfig for %s: %s: %w", cluster, detail, err)
		}
		return fmt.Errorf("minting Omni kubeconfig for %s: %w", cluster, err)
	}
	if err := os.Chmod(dest, 0o600); err != nil {
		_ = os.Remove(dest)
		return fmt.Errorf("setting permissions on %s: %w", dest, err)
	}
	return nil
}
