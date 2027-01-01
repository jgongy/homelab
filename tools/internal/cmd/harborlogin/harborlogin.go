// Package harborlogin implements the "homelabctl harbor-login" subcommand to
// fetch Harbor pull-robot credentials from kube-platform, verify OCI /v2/ auth,
// and atomically merge them into ~/.config/containers/auth.json.
package harborlogin

import (
	"context"
	"encoding/base64"
	"encoding/json"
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

func parseBearerChallenge(header string) map[string]string {
	trimmed := strings.TrimSpace(header)
	if len(trimmed) < 7 || !strings.EqualFold(trimmed[:7], "bearer ") {
		return nil
	}
	matches := bearerParamRE.FindAllStringSubmatch(trimmed[7:], -1)
	if len(matches) == 0 {
		return nil
	}
	params := make(map[string]string, len(matches))
	for _, m := range matches {
		params[m[1]] = m[2]
	}
	return params
}

func verifyHarborCredentials(ctx context.Context, httpClient *http.Client, registry, username, password, verifyRepo string) error {
	v2URL := "https://" + registry + "/v2/"
	basicRaw := base64.StdEncoding.EncodeToString([]byte(username + ":" + password))
	secrets := []string{password, basicRaw}

	probeReq, err := http.NewRequestWithContext(ctx, http.MethodGet, v2URL, nil)
	if err != nil {
		return fmt.Errorf("building registry probe request: %w", err)
	}
	probeResp, err := httpClient.Do(probeReq)
	if err != nil {
		return fmt.Errorf("connecting to %s: %s", v2URL, repo.Sanitize(err.Error(), secrets...))
	}
	_, _ = io.Copy(io.Discard, probeResp.Body)
	probeResp.Body.Close()

	if probeResp.StatusCode == http.StatusOK {
		return nil
	}
	if probeResp.StatusCode != http.StatusUnauthorized {
		return fmt.Errorf("registry probe to %s failed with HTTP %d", v2URL, probeResp.StatusCode)
	}

	challengeHeader := probeResp.Header.Get("WWW-Authenticate")
	params := parseBearerChallenge(challengeHeader)
	realm := params["realm"]
	if realm == "" {
		return fmt.Errorf("missing Bearer challenge realm from %s (WWW-Authenticate present=%v)", v2URL, challengeHeader != "")
	}

	parsedRealm, err := url.Parse(realm)
	if err != nil {
		return fmt.Errorf("parsing Harbor token realm %q: %w", realm, err)
	}
	if parsedRealm.Scheme != "https" {
		return fmt.Errorf("refusing non-HTTPS Harbor token realm scheme %q", parsedRealm.Scheme)
	}

	q := parsedRealm.Query()
	if svc := params["service"]; svc != "" {
		q.Add("service", svc)
	}
	if verifyRepo != "" {
		q.Add("scope", fmt.Sprintf("repository:%s:pull", verifyRepo))
	}
	parsedRealm.RawQuery = q.Encode()
	parsedRealm.Fragment = ""

	tokenReq, err := http.NewRequestWithContext(ctx, http.MethodGet, parsedRealm.String(), nil)
	if err != nil {
		return fmt.Errorf("building Harbor token request: %w", err)
	}
	tokenReq.Header.Set("Authorization", "Basic "+basicRaw)
	tokenReq.Header.Set("Accept", "application/json")

	tokenResp, err := httpClient.Do(tokenReq)
	if err != nil {
		return fmt.Errorf("Harbor token exchange failed: %s", repo.Sanitize(err.Error(), secrets...))
	}
	tokenBody, readErr := io.ReadAll(tokenResp.Body)
	tokenResp.Body.Close()
	if readErr != nil {
		return fmt.Errorf("reading Harbor token response: %s", repo.Sanitize(readErr.Error(), secrets...))
	}
	if tokenResp.StatusCode != http.StatusOK {
		return fmt.Errorf("Harbor token exchange rejected credentials with HTTP %d", tokenResp.StatusCode)
	}

	var tokenPayload struct {
		Token       string `json:"token"`
		AccessToken string `json:"access_token"`
	}
	if err := json.Unmarshal(tokenBody, &tokenPayload); err != nil {
		return fmt.Errorf("decoding Harbor token response: %s", repo.Sanitize(err.Error(), secrets...))
	}
	bearerToken := tokenPayload.Token
	if bearerToken == "" {
		bearerToken = tokenPayload.AccessToken
	}
	if bearerToken == "" {
		return fmt.Errorf("Harbor token endpoint returned a response without a token")
	}
	secrets = append(secrets, bearerToken)

	verifyReq, err := http.NewRequestWithContext(ctx, http.MethodGet, v2URL, nil)
	if err != nil {
		return fmt.Errorf("building registry /v2/ verification request: %w", err)
	}
	verifyReq.Header.Set("Authorization", "Bearer "+bearerToken)

	verifyResp, err := httpClient.Do(verifyReq)
	if err != nil {
		return fmt.Errorf("registry /v2/ verification failed: %s", repo.Sanitize(err.Error(), secrets...))
	}
	_, _ = io.Copy(io.Discard, verifyResp.Body)
	verifyResp.Body.Close()
	if verifyResp.StatusCode != http.StatusOK {
		return fmt.Errorf("registry /v2/ verification rejected Bearer token with HTTP %d", verifyResp.StatusCode)
	}
	return nil
}

func writeAuthFile(authFile, registry, username, password string) error {
	data := make(map[string]any)
	if raw, err := os.ReadFile(authFile); err == nil {
		if len(strings.TrimSpace(string(raw))) > 0 {
			if err := json.Unmarshal(raw, &data); err != nil {
				return fmt.Errorf("existing auth file is not valid JSON: %s", authFile)
			}
			if data == nil {
				return fmt.Errorf("existing auth file root must be a JSON object: %s", authFile)
			}
		}
	} else if !os.IsNotExist(err) {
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
	auths[registry] = map[string]string{"auth": encoded}
	data["auths"] = auths

	parentDir := filepath.Dir(authFile)
	if err := os.MkdirAll(parentDir, 0o700); err != nil {
		return fmt.Errorf("creating auth directory %s: %w", parentDir, err)
	}
	if err := os.Chmod(parentDir, 0o700); err != nil {
		return fmt.Errorf("securing auth directory %s: %w", parentDir, err)
	}

	payload, err := json.MarshalIndent(data, "", "  ")
	if err != nil {
		return fmt.Errorf("encoding auth.json: %w", err)
	}
	payload = append(payload, '\n')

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

	if err := tmpFile.Chmod(0o600); err != nil {
		_ = tmpFile.Close()
		return fmt.Errorf("setting permissions on temporary auth file: %w", err)
	}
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
	caFile := fs.String("ca-file", "", "CA certificate path for TLS (default: <repo-root>/ca-cert/root/ca.crt)")
	authFile := fs.String("auth-file", defaultAuthFile(), "Target OCI auth.json path")
	verifyRepo := fs.String("verify-repo", defaultVerifyRepo, "Repository scope for /v2/ verification")
	skipVerify := fs.Bool("skip-verify", false, "Skip Harbor /v2/ verification before writing")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}
	if *authFile == "" {
		return fmt.Errorf("unable to determine default auth.json path (pass --auth-file)")
	}

	var passwordBytes []byte
	err := kube.WithKubeconfig(ctx, kube.Options{
		Cluster:  kube.DefaultCluster,
		TTL:      "2m",
		RepoRoot: env.RepoRoot,
	}, func(kcPath string) error {
		var readErr error
		passwordBytes, readErr = kube.ReadSecretKey(ctx, kcPath, *namespace, *secretName, *secretKey)
		return readErr
	})
	if err != nil {
		return err
	}
	defer clear(passwordBytes)
	password := strings.TrimRight(string(passwordBytes), "\r\n")

	if !*skipVerify {
		resolvedCA := strings.TrimSpace(*caFile)
		if resolvedCA == "" {
			root, err := env.ResolveRepoRoot()
			if err != nil {
				return fmt.Errorf("resolving default CA file: %w (or pass --ca-file)", err)
			}
			resolvedCA = filepath.Join(root, repo.RootCARelPath)
		}
		httpClient, err := repo.NewHTTPClient(resolvedCA, 15*time.Second)
		if err != nil {
			return err
		}
		if err := verifyHarborCredentials(ctx, httpClient, *registry, *username, password, *verifyRepo); err != nil {
			return err
		}
	}

	if err := writeAuthFile(*authFile, *registry, *username, password); err != nil {
		return err
	}
	fmt.Fprintf(env.Stdout, "Updated OCI pull credentials for %s in %s.\n", *registry, *authFile)
	return nil
}
