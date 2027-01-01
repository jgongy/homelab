// Package omni authenticates to Omni via short-lived service account keys
// stored in OpenBao and invokes omnictl without interactive browser auth.
package omni

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"maps"
	"net/http"
	"os"
	"os/exec"
	"slices"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/openbao"
	"github.com/jackie/homelab/tools/internal/repo"
	"golang.org/x/sys/unix"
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
		OpenBaoAddr: envOrDefault("OPENBAO_ADDR", openbao.DefaultAddr),
		KVMount:     envOrDefault("OPENBAO_KV_MOUNT", DefaultKVMount),
		SAPrefix:    strings.Trim(envOrDefault("OPENBAO_SA_PREFIX", DefaultSAPrefix), "/"),
		SAName:      envOrDefault("OMNI_SA_NAME", DefaultSAName),
		RepoRoot:    repoRoot,
	}
}

// FetchServiceAccount retrieves the Omni endpoint and service account key from
// OpenBao and revokes any temporary OpenBao token before returning.
func FetchServiceAccount(ctx context.Context, opts Options) (ServiceAccount, error) {
	if opts.OpenBaoAddr == "" {
		opts.OpenBaoAddr = openbao.DefaultAddr
	}
	if opts.KVMount == "" {
		opts.KVMount = DefaultKVMount
	}
	if opts.SAPrefix == "" {
		opts.SAPrefix = DefaultSAPrefix
	}
	if opts.SAName == "" {
		opts.SAName = DefaultSAName
	}

	httpClient := opts.HTTPClient
	if httpClient == nil {
		caFile := opts.CAFile
		if caFile == "" {
			if root := resolveRootOptional(opts.RepoRoot); root != "" {
				caFile = repo.DefaultCAFile(root)
				opts.RepoRoot = root
			}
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
	secretPath := fmt.Sprintf("/v1/%s/data/%s/%s", opts.KVMount, strings.Trim(opts.SAPrefix, "/"), opts.SAName)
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
	sa, err := FetchServiceAccount(ctx, opts)
	if err != nil {
		return err
	}
	binPath, err := exec.LookPath("omnictl")
	if err != nil {
		return fmt.Errorf("finding omnictl on PATH: %w", err)
	}
	env := MergeEnv(os.Environ(), map[string]string{
		"OMNI_ENDPOINT":            sa.Endpoint,
		"OMNI_SERVICE_ACCOUNT_KEY": sa.ServiceAccountKey,
	})
	argv := append([]string{"omnictl"}, args...)
	if err := unix.Exec(binPath, argv, env); err != nil {
		return fmt.Errorf("executing omnictl: %w", err)
	}
	return nil
}

// MintKubeconfig writes a short-lived Omni service-account kubeconfig to dest
// with 0600 permissions without writing secret output to stdout.
func MintKubeconfig(ctx context.Context, opts Options, dest, cluster, user, ttl string) error {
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
	cmd.Env = MergeEnv(os.Environ(), map[string]string{
		"OMNI_ENDPOINT":            sa.Endpoint,
		"OMNI_SERVICE_ACCOUNT_KEY": sa.ServiceAccountKey,
	})
	cmd.Stdout = io.Discard
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		detail := strings.TrimSpace(repo.Sanitize(stderr.String(), sa.ServiceAccountKey))
		if detail == "" {
			detail = repo.Sanitize(err.Error(), sa.ServiceAccountKey)
		}
		return fmt.Errorf("minting Omni kubeconfig for %s: %s", cluster, detail)
	}
	if err := os.Chmod(dest, 0o600); err != nil {
		return fmt.Errorf("setting permissions on %s: %w", dest, err)
	}
	return nil
}

// MergeEnv returns a copy of environ with keys in updates replaced or appended.
func MergeEnv(environ []string, updates map[string]string) []string {
	out := make([]string, 0, len(environ)+len(updates))
	seen := make(map[string]bool, len(updates))
	for _, entry := range environ {
		key, _, ok := strings.Cut(entry, "=")
		if ok {
			if val, replace := updates[key]; replace {
				if !seen[key] {
					out = append(out, key+"="+val)
					seen[key] = true
				}
				continue
			}
		}
		out = append(out, entry)
	}
	for _, k := range slices.Sorted(maps.Keys(updates)) {
		if !seen[k] {
			out = append(out, k+"="+updates[k])
		}
	}
	return out
}

func envOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func resolveRootOptional(override string) string {
	root, err := repo.ResolveRoot(override)
	if err != nil {
		return ""
	}
	return root
}
