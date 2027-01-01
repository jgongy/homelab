// Package seedapprole implements the "homelabctl seed-openbao-approle"
// subcommand to mint OpenBao AppRole credentials and apply them to Kubernetes.
package seedapprole

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/kube"
	"github.com/jackie/homelab/tools/internal/openbao"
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

func mintAppRoleCredentials(ctx context.Context, client *openbao.Client, mount, token, roleName string) (appRoleCredentials, error) {
	var roleResp struct {
		Data struct {
			RoleID string `json:"role_id"`
		} `json:"data"`
	}
	if err := client.Request(ctx, http.MethodGet, fmt.Sprintf("/v1/auth/%s/role/%s/role-id", mount, roleName), token, nil, &roleResp); err != nil {
		return appRoleCredentials{}, err
	}

	var secretResp struct {
		Data struct {
			SecretID string `json:"secret_id"`
		} `json:"data"`
	}
	if err := client.Request(ctx, http.MethodPost, fmt.Sprintf("/v1/auth/%s/role/%s/secret-id", mount, roleName), token, map[string]any{}, &secretResp); err != nil {
		return appRoleCredentials{}, err
	}

	if roleResp.Data.RoleID == "" || secretResp.Data.SecretID == "" {
		return appRoleCredentials{}, fmt.Errorf("failed to read role_id or mint secret_id for auth/%s/role/%s", mount, roleName)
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

	defaultAddr := strings.TrimSpace(os.Getenv("OPENBAO_ADDR"))
	if defaultAddr == "" {
		defaultAddr = openbao.DefaultAddr
	}
	cluster := fs.String("cluster", defaultCluster, "Cluster prefix for OpenBao AppRole names")
	openbaoAddr := fs.String("openbao-addr", defaultAddr, "OpenBao base URL")
	approleMount := fs.String("approle-mount", defaultAppRoleMount, "OpenBao AppRole auth mount path")
	kubeconfig := fs.String("kubeconfig", "", "Path to kubeconfig file (defaults to KUBECONFIG or ephemeral kube-platform)")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}

	var caFile string
	resolvedRoot := env.RepoRoot
	if root, err := env.ResolveRepoRoot(); err == nil {
		resolvedRoot = root
		caFile = repo.DefaultCAFile(root)
	}
	httpClient, err := repo.NewHTTPClient(caFile, 30*time.Second)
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
			creds, err := mintAppRoleCredentials(ctx, client, *approleMount, token, roleName)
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
		cmdArgs := make([]string, 0, 5)
		if kcPath != "" {
			cmdArgs = append(cmdArgs, "--kubeconfig", kcPath)
		}
		cmdArgs = append(cmdArgs, "apply", "-f", "-")
		cmd := exec.CommandContext(ctx, "kubectl", cmdArgs...)
		cmd.Stdin = bytes.NewReader(manifestBytes)
		cmd.Stdout = env.Stdout
		cmd.Stderr = env.Stderr
		return cmd.Run()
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
