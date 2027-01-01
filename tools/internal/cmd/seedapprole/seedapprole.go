// Package seedapprole implements the "homelabctl seed-openbao-approle"
// subcommand to mint OpenBao AppRole credentials and apply them to Kubernetes.
package seedapprole

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/kube"
	"github.com/jackie/homelab/tools/internal/openbao"
	"github.com/jackie/homelab/tools/internal/proc"
	"github.com/jackie/homelab/tools/internal/repo"
)

const (
	defaultAppRoleMount = "approle"
	defaultCluster      = "kube-platform"
)

type appRoleTarget struct {
	RoleSuffix string
	Namespace  string
	SecretName string
}

type appRoleCredentials struct {
	RoleID   string
	SecretID string
}

type resolvedTarget struct {
	Target appRoleTarget
	Creds  appRoleCredentials
}

var targets = []appRoleTarget{
	{RoleSuffix: "eso-rotator", Namespace: "external-secrets", SecretName: "openbao-approle-rotator"},
	{RoleSuffix: "incus-ccm", Namespace: "external-secrets", SecretName: "openbao-approle-incus-ccm"},
	{RoleSuffix: "incus-csi", Namespace: "external-secrets", SecretName: "openbao-approle-incus-csi"},
	{RoleSuffix: "openbao-autounseal", Namespace: "external-secrets", SecretName: "openbao-approle-openbao-autounseal"},
	{RoleSuffix: "openbao-tls", Namespace: "external-secrets", SecretName: "openbao-approle-openbao-tls"},
	{RoleSuffix: "openbao-ca-signer", Namespace: "external-secrets", SecretName: "openbao-approle-openbao-ca-signer"},
	{RoleSuffix: "gateway-tls", Namespace: "external-secrets", SecretName: "openbao-approle-gateway-tls"},
	{RoleSuffix: "capi-proxmox", Namespace: "external-secrets", SecretName: "openbao-approle-capi-proxmox"},
	{RoleSuffix: "tenant-internal-proxmox", Namespace: "external-secrets", SecretName: "openbao-approle-tenant-internal-proxmox"},
	{RoleSuffix: "tenant-dmz-proxmox", Namespace: "external-secrets", SecretName: "openbao-approle-tenant-dmz-proxmox"},
	{RoleSuffix: "openbao-tenants-ca-signer", Namespace: "external-secrets", SecretName: "openbao-approle-openbao-tenants-ca-signer"},
	{RoleSuffix: "kamaji-oci-tailscale", Namespace: "external-secrets", SecretName: "openbao-approle-kamaji-oci-tailscale"},
	{RoleSuffix: "kube-oci-bootstrap", Namespace: "external-secrets", SecretName: "openbao-approle-kube-oci-bootstrap"},
	{RoleSuffix: "oci-apps-tls", Namespace: "external-secrets", SecretName: "openbao-approle-oci-apps-tls"},
	{RoleSuffix: "authentik-infra-oidc", Namespace: "external-secrets", SecretName: "openbao-approle-authentik-infra-oidc"},
}

// Command returns the seed-openbao-approle subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "seed-openbao-approle",
		Summary: "Mint OpenBao AppRole credentials for External Secrets Operator and apply to Kubernetes",
		Run:     run,
	}
}

func normalizeMount(mount string) (string, error) {
	trimmed := strings.Trim(strings.TrimSpace(mount), "/")
	if trimmed == "" {
		return "", errors.New("--approle-mount must not be empty")
	}
	return trimmed, nil
}

func mintAppRoleCredentials(ctx context.Context, client *openbao.Client, mount, token, roleName string) (appRoleCredentials, error) {
	cleanMount, err := normalizeMount(mount)
	if err != nil {
		return appRoleCredentials{}, err
	}

	var roleResp struct {
		Data struct {
			RoleID string `json:"role_id"`
		} `json:"data"`
	}
	if err := client.Request(ctx, http.MethodGet, fmt.Sprintf("/v1/auth/%s/role/%s/role-id", cleanMount, roleName), token, nil, &roleResp); err != nil {
		return appRoleCredentials{}, err
	}

	var secretResp struct {
		Data struct {
			SecretID string `json:"secret_id"`
		} `json:"data"`
	}
	if err := client.Request(ctx, http.MethodPost, fmt.Sprintf("/v1/auth/%s/role/%s/secret-id", cleanMount, roleName), token, map[string]any{}, &secretResp); err != nil {
		return appRoleCredentials{}, err
	}

	if roleResp.Data.RoleID == "" || secretResp.Data.SecretID == "" {
		return appRoleCredentials{}, fmt.Errorf("failed to read role_id or mint secret_id for auth/%s/role/%s", cleanMount, roleName)
	}
	return appRoleCredentials{
		RoleID:   roleResp.Data.RoleID,
		SecretID: secretResp.Data.SecretID,
	}, nil
}

func buildManifests(resolved []resolvedTarget) map[string]any {
	items := make([]any, 0, len(resolved)+1)
	items = append(items, map[string]any{
		"apiVersion": "v1",
		"kind":       "Namespace",
		"metadata": map[string]any{
			"name": "external-secrets",
		},
	})
	for _, r := range resolved {
		items = append(items, map[string]any{
			"apiVersion": "v1",
			"kind":       "Secret",
			"metadata": map[string]any{
				"name":      r.Target.SecretName,
				"namespace": r.Target.Namespace,
			},
			"type": "Opaque",
			"stringData": map[string]string{
				"role_id":   r.Creds.RoleID,
				"secret_id": r.Creds.SecretID,
			},
		})
	}
	return map[string]any{
		"apiVersion": "v1",
		"kind":       "List",
		"items":      items,
	}
}

func run(ctx context.Context, env cli.Env, args []string) error {
	fs := flag.NewFlagSet("seed-openbao-approle", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)

	cluster := fs.String("cluster", defaultCluster, "Cluster prefix for OpenBao AppRole names")
	openbaoAddr := fs.String("openbao-addr", proc.EnvOrDefault("OPENBAO_ADDR", openbao.DefaultAddr), "OpenBao base URL")
	approleMount := fs.String("approle-mount", defaultAppRoleMount, "OpenBao AppRole auth mount path")
	var caFile string
	var caFileSet bool
	fs.Func("ca-file", "CA certificate path for OpenBao TLS (empty string uses system CAs)", func(v string) error {
		caFile = v
		caFileSet = true
		return nil
	})
	kubeconfig := fs.String("kubeconfig", "", "Path to kubeconfig file (defaults to KUBECONFIG or ephemeral kube-platform)")

	if err := cli.ParseFlags(fs, args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}
	cleanMount, err := normalizeMount(*approleMount)
	if err != nil {
		return &cli.ExitError{Code: 2, Err: err}
	}

	var resolvedCA string
	resolvedRoot := env.RepoRoot
	if caFileSet {
		resolvedCA = strings.TrimSpace(caFile)
	} else {
		var err error
		resolvedCA, resolvedRoot, err = repo.ResolveOptionalCAFile(env.RepoRoot)
		if err != nil {
			return err
		}
	}

	httpClient, err := repo.NewHTTPClient(resolvedCA, 30*time.Second)
	if err != nil {
		return err
	}
	client, err := openbao.NewClient(*openbaoAddr, httpClient)
	if err != nil {
		return err
	}

	resolved := make([]resolvedTarget, 0, len(targets))
	err = client.WithToken(ctx, openbao.TokenSource{
		EnvRoleIDKey:      "OPENBAO_ROLE_ID",
		EnvSecretIDKey:    "OPENBAO_SECRET_ID",
		EnvAppRoleFileKey: "OPENBAO_APPROLE_FILE",
		RepoRoot:          resolvedRoot,
	}, func(token string) error {
		for _, target := range targets {
			roleName := fmt.Sprintf("%s-%s", *cluster, target.RoleSuffix)
			creds, err := mintAppRoleCredentials(ctx, client, cleanMount, token, roleName)
			if err != nil {
				return err
			}
			resolved = append(resolved, resolvedTarget{Target: target, Creds: creds})
		}
		return nil
	})
	if err != nil {
		return err
	}

	manifestBytes, err := json.Marshal(buildManifests(resolved))
	if err != nil {
		return fmt.Errorf("marshaling Kubernetes manifests: %w", err)
	}
	defer clear(manifestBytes)

	apply := func(kcPath string) error {
		argv := []string{"kubectl", "--kubeconfig", kcPath, "apply", "-f", "-"}
		return proc.Run(ctx, bytes.NewReader(manifestBytes), env.Stdout, env.Stderr, os.Environ(), argv)
	}

	if *kubeconfig != "" {
		return apply(*kubeconfig)
	}
	return kube.WithKubeconfig(ctx, kube.Options{
		Cluster:  *cluster,
		TTL:      "1m",
		RepoRoot: resolvedRoot,
	}, apply)
}
