// Package harborlogin implements the "homelabctl harbor-login" subcommand to
// fetch Harbor pull-robot credentials from kube-platform, verify OCI /v2/ auth,
// and atomically merge them into ~/.config/containers/auth.json.
package harborlogin

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/kube"
	"github.com/jackie/homelab/tools/internal/repo"
)

const (
	defaultRegistry   = "harbor.platform.kube.internal.jackie.gg"
	defaultUsername   = "robot$artifacts-pull"
	defaultNamespace  = "harbor"
	defaultSecretName = "harbor-artifacts-pull"
	defaultSecretKey  = "password"
	defaultVerifyRepo = "artifacts/rightsizing-bot"
	maxResponseBytes  = 1 << 20
)

var bearerParamRE = regexp.MustCompile(`([A-Za-z0-9_]+)="([^"]*)"`)

// Command returns the harbor-login subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "harbor-login",
		Summary: "Fetch Harbor pull credentials from kube-platform and update OCI auth.json",
		Run:     run,
	}
}

func defaultAuthFile() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return ""
	}
	return filepath.Join(home, ".config", "containers", "auth.json")
}

func normalizeRegistry(registry string) string {
	trimmed := strings.TrimSpace(registry)
	trimmed = strings.TrimPrefix(trimmed, "https://")
	trimmed = strings.TrimPrefix(trimmed, "http://")
	return strings.TrimRight(trimmed, "/")
}

func parseBearerChallenge(headers []string) map[string]string {
	for _, header := range headers {
		trimmed := strings.TrimSpace(header)
		scheme, rest, ok := cutWhitespace(trimmed)
		if !ok || !strings.EqualFold(scheme, "bearer") {
			continue
		}
		matches := bearerParamRE.FindAllStringSubmatch(rest, -1)
		if len(matches) == 0 {
			continue
		}
		params := make(map[string]string, len(matches))
		for _, m := range matches {
			params[strings.ToLower(m[1])] = m[2]
		}
		return params
	}
	return nil
}

func cutWhitespace(s string) (before, after string, ok bool) {
	idx := strings.IndexAny(s, " \t")
	if idx < 0 {
		return "", "", false
	}
	return s[:idx], strings.TrimLeft(s[idx:], " \t"), true
}

func verifyHarborCredentials(ctx context.Context, httpClient *http.Client, registry, username, password, verifyRepo string) error {
	host := normalizeRegistry(registry)
	if host == "" {
		return errors.New("registry hostname must not be empty")
	}
	v2URL := "https://" + host + "/v2/"
	basicRaw := base64.StdEncoding.EncodeToString([]byte(username + ":" + password))
	secrets := []string{password, basicRaw}

	params, done, err := probeRegistry(ctx, httpClient, v2URL, secrets)
	if err != nil || done {
		return err
	}

	tokenURL, err := buildTokenURL(params, verifyRepo)
	if err != nil {
		return err
	}

	bearerToken, err := exchangeBearerToken(ctx, httpClient, tokenURL, basicRaw, secrets)
	if err != nil {
		return err
	}
	secrets = append(secrets, bearerToken)
	return verifyBearerToken(ctx, httpClient, v2URL, bearerToken, secrets)
}

func probeRegistry(ctx context.Context, httpClient *http.Client, v2URL string, secrets []string) (params map[string]string, ok200 bool, err error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, v2URL, nil)
	if err != nil {
		return nil, false, fmt.Errorf("building registry probe request: %w", err)
	}
	resp, err := httpClient.Do(req)
	if err != nil {
		return nil, false, fmt.Errorf("connecting to %s: %s", v2URL, repo.Sanitize(err.Error(), secrets...))
	}
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
	resp.Body.Close()

	if resp.StatusCode == http.StatusOK {
		return nil, true, nil
	}
	if resp.StatusCode != http.StatusUnauthorized {
		return nil, false, fmt.Errorf("registry probe to %s failed with HTTP %d", v2URL, resp.StatusCode)
	}

	headers := resp.Header.Values("WWW-Authenticate")
	params = parseBearerChallenge(headers)
	if params["realm"] == "" {
		return nil, false, fmt.Errorf("missing Bearer challenge realm from %s (WWW-Authenticate present=%v)", v2URL, len(headers) > 0)
	}
	return params, false, nil
}

func buildTokenURL(params map[string]string, verifyRepo string) (string, error) {
	realm := params["realm"]
	parsedRealm, err := url.Parse(realm)
	if err != nil {
		return "", fmt.Errorf("parsing Harbor token realm %q: %w", realm, err)
	}
	if parsedRealm.Scheme != "https" || parsedRealm.Host == "" {
		return "", fmt.Errorf("refusing non-HTTPS or hostless Harbor token realm %q", realm)
	}
	q := parsedRealm.Query()
	if svc := params["service"]; svc != "" {
		q.Set("service", svc)
	}
	if verifyRepo != "" {
		q.Set("scope", fmt.Sprintf("repository:%s:pull", verifyRepo))
	}
	parsedRealm.RawQuery = q.Encode()
	parsedRealm.Fragment = ""
	return parsedRealm.String(), nil
}

func exchangeBearerToken(ctx context.Context, httpClient *http.Client, tokenURL, basicRaw string, secrets []string) (string, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, tokenURL, nil)
	if err != nil {
		return "", fmt.Errorf("building Harbor token request: %w", err)
	}
	req.Header.Set("Authorization", "Basic "+basicRaw)
	req.Header.Set("Accept", "application/json")

	resp, err := httpClient.Do(req)
	if err != nil {
		return "", fmt.Errorf("Harbor token exchange failed: %s", repo.Sanitize(err.Error(), secrets...))
	}
	body, readErr := io.ReadAll(io.LimitReader(resp.Body, maxResponseBytes))
	resp.Body.Close()
	defer clear(body)
	if readErr != nil {
		return "", fmt.Errorf("reading Harbor token response: %s", repo.Sanitize(readErr.Error(), secrets...))
	}
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("Harbor token exchange rejected credentials with HTTP %d", resp.StatusCode)
	}

	var payload struct {
		Token       string `json:"token"`
		AccessToken string `json:"access_token"`
	}
	if err := json.Unmarshal(body, &payload); err != nil {
		return "", fmt.Errorf("decoding Harbor token response: %s", repo.Sanitize(err.Error(), secrets...))
	}
	token := payload.Token
	if token == "" {
		token = payload.AccessToken
	}
	if token == "" {
		return "", errors.New("Harbor token endpoint returned a response without a token")
	}
	return token, nil
}

func verifyBearerToken(ctx context.Context, httpClient *http.Client, v2URL, bearerToken string, secrets []string) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, v2URL, nil)
	if err != nil {
		return fmt.Errorf("building registry /v2/ verification request: %w", err)
	}
	req.Header.Set("Authorization", "Bearer "+bearerToken)

	resp, err := httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("registry /v2/ verification failed: %s", repo.Sanitize(err.Error(), secrets...))
	}
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("registry /v2/ verification rejected Bearer token with HTTP %d", resp.StatusCode)
	}
	return nil
}

func writeAuthFile(authFile, registry, username, password string) error {
	host := normalizeRegistry(registry)
	data := make(map[string]any)
	if raw, err := os.ReadFile(authFile); err == nil {
		defer clear(raw)
		if len(bytes.TrimSpace(raw)) > 0 {
			if err := json.Unmarshal(raw, &data); err != nil {
				return fmt.Errorf("existing auth file is not valid JSON: %s", authFile)
			}
			if data == nil {
				return fmt.Errorf("existing auth file root must be a JSON object: %s", authFile)
			}
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("reading existing auth file %s: %w", authFile, err)
	}

	var auths map[string]any
	if existing, ok := data["auths"]; !ok || existing == nil {
		auths = make(map[string]any)
	} else if typed, ok := existing.(map[string]any); ok {
		auths = typed
	} else {
		return fmt.Errorf("existing auth file 'auths' field must be an object: %s", authFile)
	}

	encoded := base64.StdEncoding.EncodeToString([]byte(username + ":" + password))
	auths[host] = map[string]string{"auth": encoded}
	data["auths"] = auths

	parentDir := filepath.Dir(authFile)
	if err := os.MkdirAll(parentDir, 0o700); err != nil {
		return fmt.Errorf("creating auth directory %s: %w", parentDir, err)
	}

	payload, err := json.MarshalIndent(data, "", "  ")
	if err != nil {
		return fmt.Errorf("encoding auth.json: %w", err)
	}
	defer clear(payload)
	payload = append(payload, '\n')

	// os.CreateTemp creates the temporary file with mode 0600.
	tmpFile, err := os.CreateTemp(parentDir, ".auth.*.json.tmp")
	if err != nil {
		return fmt.Errorf("creating temporary auth file: %w", err)
	}
	tmpPath := tmpFile.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpPath)
		}
	}()

	if _, err := tmpFile.Write(payload); err != nil {
		_ = tmpFile.Close()
		return fmt.Errorf("writing temporary auth file: %w", err)
	}
	if err := tmpFile.Close(); err != nil {
		return fmt.Errorf("closing temporary auth file: %w", err)
	}
	if err := os.Rename(tmpPath, authFile); err != nil {
		return fmt.Errorf("atomically replacing %s: %w", authFile, err)
	}
	cleanup = false
	return nil
}

func run(ctx context.Context, env cli.Env, args []string) error {
	fs := flag.NewFlagSet("harbor-login", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)

	registry := fs.String("registry", defaultRegistry, "Harbor OCI registry hostname")
	username := fs.String("username", defaultUsername, "Harbor robot account username")
	namespace := fs.String("namespace", defaultNamespace, "Kubernetes namespace of Harbor pull secret")
	secretName := fs.String("secret-name", defaultSecretName, "Kubernetes Secret name")
	secretKey := fs.String("secret-key", defaultSecretKey, "Key inside Kubernetes Secret data")
	var caFile string
	var caFileSet bool
	fs.Func("ca-file", "CA certificate path for TLS (empty string uses system CAs; default: $HOMELAB_CA_FILE or <repo-root>/ca-cert/root/ca.crt)", func(v string) error {
		caFile = v
		caFileSet = true
		return nil
	})
	authFile := fs.String("auth-file", defaultAuthFile(), "Target OCI auth.json path")
	verifyRepo := fs.String("verify-repo", defaultVerifyRepo, "Repository scope for /v2/ verification")
	skipVerify := fs.Bool("skip-verify", false, "Skip Harbor /v2/ verification before writing")

	if err := cli.ParseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}
	if *authFile == "" {
		return errors.New("unable to determine default auth.json path (pass --auth-file)")
	}

	password, err := kube.ReadClusterSecretKey(ctx, kube.Options{
		Cluster:  kube.DefaultCluster,
		TTL:      "2m",
		RepoRoot: env.RepoRoot,
	}, *namespace, *secretName, *secretKey)
	if err != nil {
		return err
	}

	host := normalizeRegistry(*registry)
	if !*skipVerify {
		resolvedCA, err := repo.ResolveCAFile(env.RepoRoot, caFile, caFileSet)
		if err != nil {
			return err
		}
		httpClient, err := repo.NewHTTPClient(resolvedCA, 15*time.Second)
		if err != nil {
			return err
		}
		if err := verifyHarborCredentials(ctx, httpClient, host, *username, password, *verifyRepo); err != nil {
			return err
		}
	}

	if err := writeAuthFile(*authFile, host, *username, password); err != nil {
		return err
	}
	fmt.Fprintf(env.Stdout, "Updated OCI pull credentials for %s in %s.\n", host, *authFile)
	return nil
}
