// Package openbao provides a minimal HTTPS OpenBao client with AppRole login
// and automatic self-revocation for short-lived operator tokens.
package openbao

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/repo"
)

// DefaultAddr is the homelab OpenBao HTTPS endpoint.
const DefaultAddr = "https://openbao.internal.jackie.gg"

const maxResponseBytes = 4 << 20

// Client talks to an OpenBao HTTP API.
type Client struct {
	baseURL    string
	httpClient *http.Client
}

// NewClient creates an OpenBao client targeting baseURL. If httpClient is nil,
// a default client with a 30s timeout is created.
func NewClient(baseURL string, httpClient *http.Client) (*Client, error) {
	trimmed := strings.TrimRight(strings.TrimSpace(baseURL), "/")
	parsed, err := url.Parse(trimmed)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" || parsed.RawQuery != "" || parsed.Fragment != "" {
		return nil, fmt.Errorf("invalid OpenBao base URL %q", baseURL)
	}
	if httpClient == nil {
		httpClient = &http.Client{Timeout: 30 * time.Second}
	}
	return &Client{
		baseURL:    trimmed,
		httpClient: httpClient,
	}, nil
}

// Request sends a JSON HTTP request to OpenBao and optionally decodes the
// response JSON into dst.
func (c *Client) Request(ctx context.Context, method, path, token string, payload, dst any) error {
	return c.request(ctx, method, path, token, payload, dst)
}

func (c *Client) request(ctx context.Context, method, path, token string, payload, dst any, extraSecrets ...string) error {
	var body io.Reader
	if payload != nil {
		raw, err := json.Marshal(payload)
		if err != nil {
			return fmt.Errorf("marshaling OpenBao request body: %w", err)
		}
		defer clear(raw)
		body = bytes.NewReader(raw)
	}

	reqURL := c.baseURL + "/" + strings.TrimLeft(path, "/")
	req, err := http.NewRequestWithContext(ctx, method, reqURL, body)
	if err != nil {
		return fmt.Errorf("building OpenBao %s %s request: %w", method, path, err)
	}
	req.Header.Set("Accept", "application/json")
	if token != "" {
		req.Header.Set("X-Vault-Token", token)
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}

	secrets := append([]string{token}, extraSecrets...)

	resp, err := c.httpClient.Do(req)
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("OpenBao %s %s: %w", method, path, ctx.Err())
		}
		return fmt.Errorf("OpenBao %s %s: %s", method, path, repo.Sanitize(err.Error(), secrets...))
	}
	defer resp.Body.Close()

	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, maxResponseBytes))
	defer clear(respBytes)
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("reading OpenBao %s %s response: %w", method, path, ctx.Err())
		}
		return fmt.Errorf("reading OpenBao %s %s response: %s", method, path, repo.Sanitize(err.Error(), secrets...))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		detail := repo.TruncateUTF8(strings.TrimSpace(repo.Sanitize(string(respBytes), secrets...)), 200)
		return fmt.Errorf("OpenBao %s %s failed with HTTP %d: %s", method, path, resp.StatusCode, detail)
	}
	if dst == nil || len(bytes.TrimSpace(respBytes)) == 0 {
		return nil
	}
	if err := json.Unmarshal(respBytes, dst); err != nil {
		return fmt.Errorf("decoding OpenBao %s %s response: %w", method, path, err)
	}
	return nil
}

// LoginAppRole exchanges an AppRole role_id and secret_id for a client token.
func (c *Client) LoginAppRole(ctx context.Context, roleID, secretID string) (string, error) {
	var resp struct {
		Auth struct {
			ClientToken string `json:"client_token"`
		} `json:"auth"`
	}
	err := c.request(ctx, http.MethodPost, "/v1/auth/approle/login", "", map[string]string{
		"role_id":   roleID,
		"secret_id": secretID,
	}, &resp, roleID, secretID)
	if err != nil {
		return "", err
	}
	if resp.Auth.ClientToken == "" {
		return "", errors.New("OpenBao auth/approle/login did not return client_token")
	}
	return resp.Auth.ClientToken, nil
}

// RevokeSelf revokes the supplied client token.
func (c *Client) RevokeSelf(ctx context.Context, token string) error {
	return c.Request(ctx, http.MethodPost, "/v1/auth/token/revoke-self", token, nil, nil)
}

// TokenSource controls how WithToken resolves OpenBao credentials when
// VAULT_TOKEN is not set.
type TokenSource struct {
	EnvRoleIDKey      string
	EnvSecretIDKey    string
	EnvAppRoleFileKey string
	RepoRoot          string
}

// WithToken resolves VAULT_TOKEN, explicit AppRole environment variables, or
// the SOPS-encrypted cluster_approle.sops.yaml file, invokes fn, and revokes
// any newly minted AppRole token before returning.
func (c *Client) WithToken(ctx context.Context, src TokenSource, fn func(token string) error) error {
	if envToken := strings.TrimSpace(os.Getenv("VAULT_TOKEN")); envToken != "" {
		return fn(envToken)
	}

	roleID := envTrimmed(src.EnvRoleIDKey)
	secretID := envTrimmed(src.EnvSecretIDKey)
	if (roleID == "") != (secretID == "") {
		return fmt.Errorf("both %s and %s must be set together", src.EnvRoleIDKey, src.EnvSecretIDKey)
	}
	if roleID == "" {
		approleFile := envTrimmed(src.EnvAppRoleFileKey)
		if approleFile == "" {
			root := src.RepoRoot
			if root == "" {
				var err error
				root, err = repo.ResolveRoot("")
				if err != nil {
					return err
				}
			}
			approleFile = filepath.Join(root, repo.AppRoleRelPath)
		}
		var creds struct {
			RoleID   string `json:"role_id"`
			SecretID string `json:"secret_id"`
		}
		if err := repo.DecryptSOPSJSON(ctx, approleFile, &creds); err != nil {
			return err
		}
		roleID = strings.TrimSpace(creds.RoleID)
		secretID = strings.TrimSpace(creds.SecretID)
		if roleID == "" || secretID == "" {
			return fmt.Errorf("AppRole file %s is missing role_id or secret_id", approleFile)
		}
	}

	token, err := c.LoginAppRole(ctx, roleID, secretID)
	if err != nil {
		return err
	}
	defer func() {
		revokeCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
		defer cancel()
		_ = c.RevokeSelf(revokeCtx, token)
	}()
	return fn(token)
}

func envTrimmed(key string) string {
	if key == "" {
		return ""
	}
	return strings.TrimSpace(os.Getenv(key))
}
