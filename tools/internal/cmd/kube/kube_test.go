package kube

import (
	"bytes"
	"testing"

	"github.com/google/go-cmp/cmp"
	"github.com/jackie/homelab/tools/internal/cli"
	internalKube "github.com/jackie/homelab/tools/internal/kube"
)

func TestParseArgs(t *testing.T) {
	var stderr bytes.Buffer
	env := cli.Env{RepoRoot: "/repo", Stderr: &stderr}

	opts, cmdArgs, err := parseArgs(env, []string{"-c", "kube-oci", "--ttl", "15m", "--user", "ops", "--lan", "--force-mint", "--", "kubectl", "get", "nodes"})
	if err != nil {
		t.Fatalf("parseArgs: %v", err)
	}
	wantOpts := internalKube.Options{
		Cluster:   "kube-oci",
		TTL:       "15m",
		User:      "ops",
		RepoRoot:  "/repo",
		LAN:       true,
		ForceMint: true,
	}
	if diff := cmp.Diff(wantOpts, opts); diff != "" {
		t.Errorf("opts mismatch (-want +got):\n%s", diff)
	}
	wantCmd := []string{"kubectl", "get", "nodes"}
	if diff := cmp.Diff(wantCmd, cmdArgs); diff != "" {
		t.Errorf("cmdArgs mismatch (-want +got):\n%s", diff)
	}
}

func TestParseArgsRequiresCommand(t *testing.T) {
	var stderr bytes.Buffer
	_, _, err := parseArgs(cli.Env{Stderr: &stderr}, []string{"--cluster", "kube-platform"})
	if err == nil {
		t.Fatalf("parseArgs succeeded without command, want error")
	}
}
