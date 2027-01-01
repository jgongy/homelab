// Command homelabctl provides local operator helpers for Omni, Kubernetes,
// OpenTofu, SOPS, Harbor, Authentik, and OpenBao across the homelab repository.
package main

import (
	"context"
	"os"
	"os/signal"
	"syscall"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/cmd/harborlogin"
	"github.com/jackie/homelab/tools/internal/cmd/kube"
	"github.com/jackie/homelab/tools/internal/cmd/mcp"
	"github.com/jackie/homelab/tools/internal/cmd/omnictl"
	"github.com/jackie/homelab/tools/internal/cmd/seedapprole"
	"github.com/jackie/homelab/tools/internal/cmd/sopsagekey"
	"github.com/jackie/homelab/tools/internal/cmd/tofu"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	commands := []cli.Command{
		omnictl.Command(),
		kube.Command(),
		tofu.Command(),
		sopsagekey.Command(),
		harborlogin.Command(),
		mcp.Command(),
		seedapprole.Command(),
	}
	code := cli.Run(ctx, cli.Env{}, commands, os.Args[1:])
	stop()
	os.Exit(code)
}
