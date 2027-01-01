// Package omnictl implements the "homelabctl omnictl" subcommand.
package omnictl

import (
	"context"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/omni"
)

// Command returns the omnictl subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "omnictl",
		Summary: "Run omnictl authenticated with a short-lived Omni service account from OpenBao",
		Run:     run,
	}
}

func run(ctx context.Context, env cli.Env, args []string) error {
	return omni.Exec(ctx, omni.OptionsFromEnv(env.RepoRoot), args)
}
