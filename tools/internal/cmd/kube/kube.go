// Package kube implements the "homelabctl kube" subcommand for running
// commands with ephemeral kubeconfigs across kube-platform and Kamaji tenants.
package kube

import (
	"context"
	"flag"
	"fmt"

	"github.com/jackie/homelab/tools/internal/cli"
	internalKube "github.com/jackie/homelab/tools/internal/kube"
)

// Command returns the kube subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "kube",
		Summary: "Run a command with an ephemeral kubeconfig for kube-platform or Kamaji tenants",
		Run:     run,
	}
}

func parseArgs(env cli.Env, args []string) (internalKube.Options, []string, error) {
	fs := flag.NewFlagSet("kube", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)

	opts := internalKube.Options{
		Cluster:  internalKube.DefaultCluster,
		TTL:      internalKube.DefaultTTL,
		User:     internalKube.DefaultUser,
		RepoRoot: env.RepoRoot,
	}
	fs.StringVar(&opts.Cluster, "cluster", opts.Cluster, "Target cluster (kube-platform, kube-internal, kube-dmz, kube-oci)")
	fs.StringVar(&opts.Cluster, "c", opts.Cluster, "Shorthand for --cluster")
	fs.StringVar(&opts.TTL, "ttl", opts.TTL, "Omni service-account kubeconfig TTL")
	fs.StringVar(&opts.User, "user", opts.User, "Omni service-account subject name")
	fs.BoolVar(&opts.LAN, "lan", false, "Rewrite kube-oci API endpoint to LAN IPv6 address")
	fs.BoolVar(&opts.ForceMint, "force-mint", false, "Mint a fresh kubeconfig even if KUBECONFIG is set")
	fs.Usage = func() {
		fmt.Fprintln(env.Stderr, "Usage: homelabctl kube [flags] -- <command> [args...]")
		fmt.Fprintln(env.Stderr)
		fs.PrintDefaults()
	}

	if err := fs.Parse(args); err != nil {
		return internalKube.Options{}, nil, err
	}
	cmdArgs := fs.Args()
	if len(cmdArgs) == 0 {
		return internalKube.Options{}, nil, &cli.ExitError{
			Code: 2,
			Err:  fmt.Errorf("a command after '--' is required"),
		}
	}
	return opts, cmdArgs, nil
}

func run(ctx context.Context, env cli.Env, args []string) error {
	opts, cmdArgs, err := parseArgs(env, args)
	if err != nil {
		return err
	}
	return internalKube.RunCommand(ctx, opts, env.Stdin, env.Stdout, env.Stderr, cmdArgs)
}
