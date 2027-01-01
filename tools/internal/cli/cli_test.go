package cli

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"strings"
	"testing"
)

func TestRunDispatchAndExitCodes(t *testing.T) {
	var gotRoot string
	var gotArgs []string
	cmds := []Command{
		{
			Name:    "ok",
			Summary: "Succeed and record args",
			Run: func(_ context.Context, env Env, args []string) error {
				gotRoot = env.RepoRoot
				gotArgs = args
				_, _ = env.Stdout.Write([]byte("done\n"))
				return nil
			},
		},
		{
			Name:    "silent-exit",
			Summary: "Exit with code without stderr output",
			Run: func(_ context.Context, _ Env, _ []string) error {
				return &ExitError{Code: 42}
			},
		},
		{
			Name:    "help-flag",
			Summary: "Return flag.ErrHelp",
			Run: func(_ context.Context, _ Env, _ []string) error {
				return flag.ErrHelp
			},
		},
		{
			Name:    "fail",
			Summary: "Return plain error",
			Run: func(_ context.Context, _ Env, _ []string) error {
				return errors.New("boom")
			},
		},
	}

	t.Run("success with global repo-root", func(t *testing.T) {
		var stdout, stderr bytes.Buffer
		code := Run(context.Background(), Env{Stdout: &stdout, Stderr: &stderr}, cmds, []string{"--repo-root", "/tmp/hl", "ok", "a", "b"})
		if code != 0 {
			t.Fatalf("Run() = %d, want 0 (stderr: %s)", code, stderr.String())
		}
		if gotRoot != "/tmp/hl" {
			t.Errorf("RepoRoot = %q, want /tmp/hl", gotRoot)
		}
		if strings.Join(gotArgs, ",") != "a,b" {
			t.Errorf("args = %v, want [a b]", gotArgs)
		}
		if stdout.String() != "done\n" {
			t.Errorf("stdout = %q, want %q", stdout.String(), "done\n")
		}
	})

	t.Run("silent exit code", func(t *testing.T) {
		var stderr bytes.Buffer
		code := Run(context.Background(), Env{Stderr: &stderr}, cmds, []string{"silent-exit"})
		if code != 42 {
			t.Errorf("Run() = %d, want 42", code)
		}
		if stderr.Len() != 0 {
			t.Errorf("stderr = %q, want empty", stderr.String())
		}
	})

	t.Run("subcommand help returns 0", func(t *testing.T) {
		var stderr bytes.Buffer
		code := Run(context.Background(), Env{Stderr: &stderr}, cmds, []string{"help-flag"})
		if code != 0 {
			t.Errorf("Run() = %d, want 0", code)
		}
	})

	t.Run("plain error returns 1", func(t *testing.T) {
		var stderr bytes.Buffer
		code := Run(context.Background(), Env{Stderr: &stderr}, cmds, []string{"fail"})
		if code != 1 {
			t.Errorf("Run() = %d, want 1", code)
		}
		if !strings.Contains(stderr.String(), "ERROR: boom") {
			t.Errorf("stderr = %q, want ERROR: boom", stderr.String())
		}
	})

	t.Run("unknown command prints usage and returns 2", func(t *testing.T) {
		var stderr bytes.Buffer
		code := Run(context.Background(), Env{Stderr: &stderr}, cmds, []string{"missing"})
		if code != 2 {
			t.Errorf("Run() = %d, want 2", code)
		}
		if !strings.Contains(stderr.String(), "ok") || !strings.Contains(stderr.String(), "unknown subcommand") {
			t.Errorf("stderr = %q, want usage listing commands", stderr.String())
		}
	})

	t.Run("help command lists all commands", func(t *testing.T) {
		var stdout, stderr bytes.Buffer
		code := Run(context.Background(), Env{Stdout: &stdout, Stderr: &stderr}, cmds, []string{"help"})
		if code != 0 {
			t.Errorf("Run() = %d, want 0", code)
		}
		if !strings.Contains(stdout.String(), "Succeed and record args") {
			t.Errorf("stdout = %q, want command summary", stdout.String())
		}
	})
}
