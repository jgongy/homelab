package exporter

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/jackie/homelab/vyos/internal/config"
)

const maxArchiveFileBytes = 2 << 20 // 2 MiB per YAML config file

// ConfigLoader returns the latest desired VyosConfig and its Git revision SHA.
type ConfigLoader interface {
	Load(ctx context.Context) (*config.VyosConfig, string, error)
}

// ForgejoConfigLoader fetches vyos/config/ from Forgejo over internal HTTP,
// caching by branch HEAD SHA so archives are only downloaded on new commits.
type ForgejoConfigLoader struct {
	APIBase      string
	Owner        string
	Repo         string
	Branch       string
	ConfigSubdir string // defaults to "vyos/config"
	UsernamePath string
	PasswordPath string
	HTTPClient   *http.Client

	mu        sync.Mutex
	cachedSHA string
	cachedCfg *config.VyosConfig
}

// Load checks the branch HEAD SHA and refreshes the parsed VyosConfig on change.
func (l *ForgejoConfigLoader) Load(ctx context.Context) (*config.VyosConfig, string, error) {
	user, pass, err := l.readCreds()
	if err != nil {
		return nil, "", err
	}

	sha, err := l.fetchBranchSHA(ctx, user, pass)
	if err != nil {
		return nil, "", err
	}

	l.mu.Lock()
	if sha != "" && sha == l.cachedSHA && l.cachedCfg != nil {
		cfg := l.cachedCfg
		l.mu.Unlock()
		return cfg, sha, nil
	}
	l.mu.Unlock()

	cfg, err := l.fetchAndLoadArchive(ctx, sha, user, pass)
	if err != nil {
		return nil, "", err
	}

	l.mu.Lock()
	l.cachedSHA = sha
	l.cachedCfg = cfg
	l.mu.Unlock()
	return cfg, sha, nil
}

func (l *ForgejoConfigLoader) httpClient() *http.Client {
	if l.HTTPClient != nil {
		return l.HTTPClient
	}
	return &http.Client{Timeout: 30 * time.Second}
}

func (l *ForgejoConfigLoader) readCreds() (string, string, error) {
	if l.UsernamePath == "" && l.PasswordPath == "" {
		return "", "", nil
	}
	uBytes, err := os.ReadFile(l.UsernamePath)
	if err != nil {
		return "", "", fmt.Errorf("reading Forgejo username: %w", err)
	}
	pBytes, err := os.ReadFile(l.PasswordPath)
	if err != nil {
		return "", "", fmt.Errorf("reading Forgejo password: %w", err)
	}
	return strings.TrimSpace(string(uBytes)), strings.TrimSpace(string(pBytes)), nil
}

func (l *ForgejoConfigLoader) fetchBranchSHA(ctx context.Context, user, pass string) (string, error) {
	base := strings.TrimRight(l.APIBase, "/")
	url := fmt.Sprintf("%s/api/v1/repos/%s/%s/branches/%s", base, l.Owner, l.Repo, l.Branch)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return "", err
	}
	if user != "" || pass != "" {
		req.SetBasicAuth(user, pass)
	}

	resp, err := l.httpClient().Do(req)
	if err != nil {
		return "", fmt.Errorf("fetching Forgejo branch %s: %w", l.Branch, err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("Forgejo branch API returned HTTP %d", resp.StatusCode)
	}

	var payload struct {
		Commit struct {
			ID string `json:"id"`
		} `json:"commit"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&payload); err != nil {
		return "", fmt.Errorf("decoding Forgejo branch response: %w", err)
	}
	if payload.Commit.ID == "" {
		return "", fmt.Errorf("Forgejo branch response missing commit.id")
	}
	return payload.Commit.ID, nil
}

func (l *ForgejoConfigLoader) fetchAndLoadArchive(ctx context.Context, sha, user, pass string) (*config.VyosConfig, error) {
	base := strings.TrimRight(l.APIBase, "/")
	url := fmt.Sprintf("%s/api/v1/repos/%s/%s/archive/%s.tar.gz", base, l.Owner, l.Repo, sha)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	if user != "" || pass != "" {
		req.SetBasicAuth(user, pass)
	}

	resp, err := l.httpClient().Do(req)
	if err != nil {
		return nil, fmt.Errorf("downloading Forgejo archive %s: %w", sha, err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("Forgejo archive API returned HTTP %d", resp.StatusCode)
	}

	tmpDir, err := os.MkdirTemp("", "vyos-config-*")
	if err != nil {
		return nil, fmt.Errorf("creating temp config dir: %w", err)
	}
	defer func() { _ = os.RemoveAll(tmpDir) }()

	subdir := strings.Trim(l.ConfigSubdir, "/")
	if subdir == "" {
		subdir = "vyos/config"
	}
	if err := extractConfigSubdir(resp.Body, subdir, tmpDir); err != nil {
		return nil, err
	}
	return config.Load(tmpDir)
}

func extractConfigSubdir(r io.Reader, subdir, destDir string) error {
	gzr, err := gzip.NewReader(r)
	if err != nil {
		return fmt.Errorf("opening gzip archive: %w", err)
	}
	defer func() { _ = gzr.Close() }()

	tr := tar.NewReader(gzr)
	prefix := subdir + "/"
	extracted := 0
	for {
		hdr, err := tr.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return fmt.Errorf("reading tar archive: %w", err)
		}
		if hdr.Typeflag != tar.TypeReg {
			continue
		}
		// Forgejo wraps archive entries in a top-level "<repo>/" directory.
		_, rest, ok := strings.Cut(strings.TrimPrefix(hdr.Name, "./"), "/")
		if !ok || !strings.HasPrefix(rest, prefix) {
			continue
		}
		rel := strings.TrimPrefix(rest, prefix)
		cleanRel := filepath.Clean(rel)
		if cleanRel == "." || strings.HasPrefix(cleanRel, "..") || filepath.IsAbs(cleanRel) {
			return fmt.Errorf("unsafe archive entry path %q", hdr.Name)
		}
		if !strings.HasSuffix(cleanRel, ".yaml") {
			continue
		}

		targetPath := filepath.Join(destDir, cleanRel)
		if err := os.MkdirAll(filepath.Dir(targetPath), 0o700); err != nil {
			return err
		}
		data, err := io.ReadAll(io.LimitReader(tr, maxArchiveFileBytes+1))
		if err != nil {
			return fmt.Errorf("reading archive entry %q: %w", hdr.Name, err)
		}
		if len(data) > maxArchiveFileBytes {
			return fmt.Errorf("archive entry %q exceeds %d bytes", hdr.Name, maxArchiveFileBytes)
		}
		if err := os.WriteFile(targetPath, data, 0o600); err != nil {
			return err
		}
		extracted++
	}
	if extracted == 0 {
		return fmt.Errorf("no YAML files found under %q in archive", subdir)
	}
	return nil
}
