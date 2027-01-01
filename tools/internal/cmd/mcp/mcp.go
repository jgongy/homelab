// Package mcp implements the "homelabctl mcp" subcommand for inspecting and
// centrally revoking homelab-mcp OAuth2 sessions and tokens in Authentik.
package mcp

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"text/tabwriter"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/kube"
	"github.com/jackie/homelab/tools/internal/repo"
)

const (
	defaultAuthentikURL    = "https://authentik.platform.kube.internal.jackie.gg"
	defaultProviderName    = "homelab-mcp"
	defaultSecretNamespace = "authentik"
	defaultSecretName      = "authentik-mcp-revoker-token"
	defaultSecretKey       = "token"
)

// Command returns the mcp subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "mcp",
		Summary: "Inspect or revoke homelab-mcp OAuth2 sessions and tokens in Authentik",
		Run:     run,
	}
}

type commonFlags struct {
	baseURL         string
	provider        string
	caFile          string
	caFileSpecified bool
	namespace       string
	secretName      string
	secretKey       string
}

func registerCommonFlags(fs *flag.FlagSet) *commonFlags {
	defaultURL := strings.TrimSpace(os.Getenv("AUTHENTIK_URL"))
	if defaultURL == "" {
		defaultURL = defaultAuthentikURL
	}
	envCA, hasEnvCA := os.LookupEnv("HOMELAB_CA_FILE")

	cf := &commonFlags{
		baseURL:         defaultURL,
		provider:        defaultProviderName,
		caFile:          envCA,
		caFileSpecified: hasEnvCA,
		namespace:       defaultSecretNamespace,
		secretName:      defaultSecretName,
		secretKey:       defaultSecretKey,
	}
	fs.StringVar(&cf.baseURL, "url", cf.baseURL, "Authentik base URL")
	fs.StringVar(&cf.provider, "provider", cf.provider, "OAuth2 provider name or client_id")
	fs.Func("ca-file", "Path to CA bundle (empty string uses system CAs)", func(v string) error {
		cf.caFile = v
		cf.caFileSpecified = true
		return nil
	})
	fs.StringVar(&cf.namespace, "namespace", cf.namespace, "Kubernetes namespace of revoker Secret")
	fs.StringVar(&cf.secretName, "secret-name", cf.secretName, "Kubernetes Secret holding API token")
	fs.StringVar(&cf.secretKey, "secret-key", cf.secretKey, "Key inside the revoker Secret")
	return cf
}

func buildClient(ctx context.Context, env cli.Env, cf *commonFlags) (*authentikClient, error) {
	token, err := resolveAPIToken(ctx, env.RepoRoot, cf.namespace, cf.secretName, cf.secretKey)
	if err != nil {
		return nil, err
	}

	caPath := strings.TrimSpace(cf.caFile)
	if !cf.caFileSpecified {
		root, err := env.ResolveRepoRoot()
		if err != nil {
			return nil, fmt.Errorf("resolving default CA file: %w (or pass --ca-file)", err)
		}
		caPath = filepath.Join(root, repo.RootCARelPath)
	}
	httpClient, err := repo.NewHTTPClient(caPath, 15*time.Second)
	if err != nil {
		return nil, err
	}
	return newAuthentikClient(cf.baseURL, token, httpClient)
}

func resolveAPIToken(ctx context.Context, repoRoot, namespace, secretName, secretKey string) (string, error) {
	if envToken := strings.TrimSpace(os.Getenv("AUTHENTIK_API_TOKEN")); envToken != "" {
		return envToken, nil
	}
	var raw []byte
	err := kube.WithKubeconfig(ctx, kube.Options{
		Cluster:  kube.DefaultCluster,
		TTL:      "1m",
		RepoRoot: repoRoot,
	}, func(kcPath string) error {
		var readErr error
		raw, readErr = kube.ReadSecretKey(ctx, kcPath, namespace, secretName, secretKey)
		return readErr
	})
	if err != nil {
		return "", err
	}
	defer clear(raw)
	return strings.TrimRight(string(raw), "\r\n"), nil
}

func run(ctx context.Context, env cli.Env, args []string) error {
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" || args[0] == "help" {
		printUsage(env.Stderr)
		if len(args) == 0 {
			return &cli.ExitError{Code: 2}
		}
		return nil
	}
	switch args[0] {
	case "sessions":
		return runSessions(ctx, env, args[1:])
	case "revoke":
		return runRevoke(ctx, env, args[1:])
	default:
		printUsage(env.Stderr)
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unknown mcp subcommand %q (expected sessions or revoke)", args[0])}
	}
}

func printUsage(w io.Writer) {
	fmt.Fprintln(w, "Usage: homelabctl mcp <sessions|revoke> [flags]")
	fmt.Fprintln(w)
	fmt.Fprintln(w, "Subcommands:")
	fmt.Fprintln(w, "  sessions  List active homelab-mcp OAuth sessions in Authentik")
	fmt.Fprintln(w, "  revoke    Revoke homelab-mcp refresh and access tokens in Authentik")
}

func runSessions(ctx context.Context, env cli.Env, args []string) error {
	fs := flag.NewFlagSet("mcp sessions", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)
	cf := registerCommonFlags(fs)
	userFilter := fs.String("user", "", "Filter sessions by Authentik username")
	includeRevoked := fs.Bool("include-revoked", false, "Include rotated/revoked/expired rows")
	jsonOut := fs.Bool("json", false, "Emit JSON output")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}

	client, err := buildClient(ctx, env, cf)
	if err != nil {
		return err
	}
	return executeSessions(ctx, client, cf.provider, *userFilter, *includeRevoked, *jsonOut, env.Stdout)
}

func executeSessions(ctx context.Context, client *authentikClient, provider, userFilter string, includeRevoked, jsonOut bool, stdout io.Writer) error {
	providerPK, err := client.findProviderPK(ctx, provider)
	if err != nil {
		return err
	}
	refreshTokens, accessTokens, err := client.listTokens(ctx, providerPK)
	if err != nil {
		return err
	}
	sessions, err := buildSessions(refreshTokens, accessTokens, userFilter, includeRevoked)
	if err != nil {
		return err
	}

	if jsonOut {
		enc := json.NewEncoder(stdout)
		enc.SetIndent("", "  ")
		return enc.Encode(map[string]any{
			"provider":    provider,
			"provider_pk": providerPK,
			"sessions":    sessions,
		})
	}
	if len(sessions) == 0 {
		fmt.Fprintf(stdout, "No active OAuth sessions found for provider %q.\n", provider)
		return nil
	}

	tw := tabwriter.NewWriter(stdout, 0, 0, 2, ' ', 0)
	if includeRevoked {
		fmt.Fprintln(tw, "SESSION\tUSER\tLOGGED IN (UTC)\tREFRESH EXPIRES\tACCESS EXPIRES\tREFRESH PK\tACCESS PKS\tSCOPES\tSTATUS")
	} else {
		fmt.Fprintln(tw, "SESSION\tUSER\tLOGGED IN (UTC)\tREFRESH EXPIRES\tACCESS EXPIRES\tREFRESH PK\tACCESS PKS\tSCOPES")
	}
	for _, s := range sessions {
		refreshCell := joinInts(s.RefreshPKs)
		accessCell := joinInts(s.AccessPKs)
		scopesCell := strings.Join(s.Scopes, " ")
		if scopesCell == "" {
			scopesCell = "-"
		}
		if includeRevoked {
			status := "active"
			if s.Inactive {
				status = "inactive"
			}
			fmt.Fprintf(tw, "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n",
				s.Session, s.User, s.LoggedInUTC, s.RefreshExpires, s.AccessExpires, refreshCell, accessCell, scopesCell, status)
		} else {
			fmt.Fprintf(tw, "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n",
				s.Session, s.User, s.LoggedInUTC, s.RefreshExpires, s.AccessExpires, refreshCell, accessCell, scopesCell)
		}
	}
	return tw.Flush()
}

func runRevoke(ctx context.Context, env cli.Env, args []string) error {
	fs := flag.NewFlagSet("mcp revoke", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)
	cf := registerCommonFlags(fs)

	var sel revokeSelector
	fs.Func("id", "Refresh (or Access) token PK to revoke along with its login session", func(v string) error {
		n, err := strconv.Atoi(v)
		if err != nil {
			return err
		}
		sel.TokenID = &n
		return nil
	})
	fs.Func("session", "Session auth_time epoch to revoke", func(v string) error {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil {
			return err
		}
		sel.SessionAuthTime = &n
		return nil
	})
	fs.StringVar(&sel.User, "user", "", "Revoke all sessions for username (or disambiguate --session)")
	fs.BoolVar(&sel.RevokeAll, "all", false, "Revoke all tokens for the homelab-mcp provider")
	dryRun := fs.Bool("dry-run", false, "Preview matching token PKs without deleting")
	jsonOut := fs.Bool("json", false, "Emit JSON output")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}

	client, err := buildClient(ctx, env, cf)
	if err != nil {
		return err
	}
	return executeRevoke(ctx, client, cf.provider, sel, *dryRun, *jsonOut, env.Stdout)
}

func executeRevoke(ctx context.Context, client *authentikClient, provider string, sel revokeSelector, dryRun, jsonOut bool, stdout io.Writer) error {
	providerPK, err := client.findProviderPK(ctx, provider)
	if err != nil {
		return err
	}
	refreshTokens, accessTokens, err := client.listTokens(ctx, providerPK)
	if err != nil {
		return err
	}
	refreshPKs, accessPKs, err := selectTokensForRevocation(refreshTokens, accessTokens, sel)
	if err != nil {
		return err
	}

	if !dryRun {
		// Delete refresh tokens before access tokens so a client cannot race and mint replacements.
		for _, pk := range refreshPKs {
			if err := client.deleteRefreshToken(ctx, pk); err != nil {
				return err
			}
		}
		for _, pk := range accessPKs {
			if err := client.deleteAccessToken(ctx, pk); err != nil {
				return err
			}
		}
	}

	if jsonOut {
		enc := json.NewEncoder(stdout)
		enc.SetIndent("", "  ")
		return enc.Encode(map[string]any{
			"provider":               provider,
			"provider_pk":            providerPK,
			"dry_run":                dryRun,
			"refresh_tokens_deleted": refreshPKs,
			"access_tokens_deleted":  accessPKs,
		})
	}
	if len(refreshPKs) == 0 && len(accessPKs) == 0 {
		fmt.Fprintf(stdout, "No matching tokens found for provider %q.\n", provider)
		return nil
	}

	verb := "Revoked"
	if dryRun {
		verb = "Would revoke"
	}
	fmt.Fprintf(stdout, "%s %d refresh token(s) %v and %d access token(s) %v for %q.\n",
		verb, len(refreshPKs), refreshPKs, len(accessPKs), accessPKs, provider)
	if !dryRun {
		fmt.Fprintln(stdout, "Active bearer tokens will be rejected by homelab-mcp once its userinfo cache expires (<=10s).")
	}
	return nil
}

func joinInts(vals []int) string {
	if len(vals) == 0 {
		return "-"
	}
	parts := make([]string, len(vals))
	for i, v := range vals {
		parts[i] = strconv.Itoa(v)
	}
	return strings.Join(parts, ",")
}
