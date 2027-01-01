package kube

import (
	"bytes"
	"errors"
	"testing"

	"github.com/google/go-cmp/cmp"
	"github.com/jackie/homelab/tools/internal/cli"
	kubecfg "github.com/jackie/homelab/tools/internal/kube"
)

func TestParseArgs(t *testing.T) {
	var stderr bytes.Buffer
	env := cli.Env{RepoRoot: "/repo", Stderr: &stderr}

	opts, cmdArgs, err := parseArgs(env, []string{"-c", "kube-oci", "--ttl", "15m", "--user", "ops", "--lan", "--force-mint", "--", "kubectl", "get", "nodes"})
	if err != nil {
		t.Fatalf("parseArgs: %v", err)
	}
	wantOpts := kubecfg.Options{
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
	if diff := cmp.Diff([]string{"kubectl", "get", "nodes"}, cmdArgs); diff != "" {
		t.Errorf("cmdArgs mismatch (-want +got):\n%s", diff)
	}

	// Default flags when none are passed.
	defOpts, defCmd, err := parseArgs(env, []string{"--", "kubectl", "version"})
	if err != nil {
		t.Fatalf("parseArgs(defaults): %v", err)
	}
	if defOpts.Cluster != kubecfg.DefaultCluster || defOpts.TTL != kubecfg.DefaultTTL || defOpts.User != kubecfg.DefaultUser {
		t.Errorf("unexpected default opts: %+v", defOpts)
	}
	if diff := cmp.Diff([]string{"kubectl", "version"}, defCmd); diff != "" {
		t.Errorf("defCmd mismatch (-want +got):\n%s", diff)
	}
}

func TestParseArgsErrors(t *testing.T) {
	var stderr bytes.Buffer
	env := cli.Env{Stderr: &stderr}

	t.Run("missing command returns exit 2", func(t *testing.T) {
		_, _, err := parseArgs(env, []string{"--cluster", "kube-platform"})
		exitErr, ok := errors.AsType[*cli.ExitError](err)
		if !ok || exitErr.Code != 2 {
			t.Fatalf("err = %v, want *cli.ExitError{Code: 2}", err)
		}
	})

	t.Run("lan with non-oci returns exit 2 even when KUBECONFIG is set", func(t *testing.T) {
		t.Setenv("KUBECONFIG", "/tmp/kc")
		_, _, err := parseArgs(env, []string{"--lan", "--", "kubectl", "get", "nodes"})
		exitErr, ok := errors.AsType[*cli.ExitError](err)
		if !ok || exitErr.Code != 2 {
			t.Fatalf("err = %v, want *cli.ExitError{Code: 2}", err)
		}
	})
}
