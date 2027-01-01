// Package omnictl implements the "homelabctl omnictl" subcommand.
package omnictl

import (
	"context"
	"os"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/omni"
	"github.com/jackie/homelab/tools/internal/proc"
)

// Command returns the omnictl subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "omnictl",
		Summary: "Run omnictl authenticated with a short-lived Omni service account from OpenBao",
		Run:     run,
	}
}

func isOfflineOmnictl(args []string) bool {
	if len(args) == 0 {
		return true
	}
	switch args[0] {
	case "-h", "--help", "help", "version":
		return true
	default:
		return false
	}
}

func run(ctx context.Context, env cli.Env, args []string) error {
	if isOfflineOmnictl(args) {
		return proc.Exec(append([]string{"omnictl"}, args...), os.Environ())
	}
	return omni.Exec(ctx, omni.OptionsFromEnv(env.RepoRoot), args)
}
