package cli

import (
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"strings"
	"testing"

	"github.com/google/go-cmp/cmp"
)

type customExit int

func (c customExit) Error() string { return fmt.Sprintf("exit %d", c) }
func (c customExit) ExitCode() int { return int(c) }

func TestRunDispatchAndExitCodes(t *testing.T) {
	t.Run("success with global repo-root", func(t *testing.T) {
		var gotRoot string
		var gotArgs []string
		cmds := []Command{{
			Name:    "ok",
			Summary: "Succeed and record args",
			Run: func(_ context.Context, env Env, args []string) error {
				gotRoot = env.RepoRoot
				gotArgs = args
				_, _ = env.Stdout.Write([]byte("done\n"))
				return nil
			},
		}}

		var stdout, stderr bytes.Buffer
		code := Run(t.Context(), Env{Stdout: &stdout, Stderr: &stderr}, cmds, []string{"--repo-root", "/tmp/hl", "ok", "a", "b"})
		if code != 0 {
			t.Fatalf("Run() = %d, want 0 (stderr: %s)", code, stderr.String())
		}
		if gotRoot != "/tmp/hl" {
			t.Errorf("RepoRoot = %q, want /tmp/hl", gotRoot)
		}
		if diff := cmp.Diff([]string{"a", "b"}, gotArgs); diff != "" {
			t.Errorf("args mismatch (-want +got):\n%s", diff)
		}
		if stdout.String() != "done\n" {
			t.Errorf("stdout = %q, want %q", stdout.String(), "done\n")
		}
	})

	t.Run("silent ExitError and external exitCoder", func(t *testing.T) {
		cmds := []Command{
			{
				Name: "silent",
				Run:  func(context.Context, Env, []string) error { return &ExitError{Code: 42} },
			},
			{
				Name: "external",
				Run:  func(context.Context, Env, []string) error { return customExit(130) },
			},
			{
				Name: "loud",
				Run:  func(context.Context, Env, []string) error { return &ExitError{Code: 2, Err: errors.New("bad arg")} },
			},
		}

		var stderr bytes.Buffer
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"silent"}); code != 42 || stderr.Len() != 0 {
			t.Errorf("silent: code=%d stderr=%q, want 42 and empty", code, stderr.String())
		}
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"external"}); code != 130 || stderr.Len() != 0 {
			t.Errorf("external: code=%d stderr=%q, want 130 and empty", code, stderr.String())
		}
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"loud"}); code != 2 || !strings.Contains(stderr.String(), "ERROR: bad arg") {
			t.Errorf("loud: code=%d stderr=%q, want 2 and ERROR: bad arg", code, stderr.String())
		}
	})

	t.Run("ParseFlags avoids duplicate stderr and exits 2", func(t *testing.T) {
		cmds := []Command{{
			Name: "flagged",
			Run: func(_ context.Context, env Env, args []string) error {
				fs := flag.NewFlagSet("flagged", flag.ContinueOnError)
				fs.SetOutput(env.Stderr)
				return ParseFlags(fs, args)
			},
		}}

		var stderr bytes.Buffer
		code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"flagged", "--unknown"})
		if code != 2 {
			t.Errorf("code = %d, want 2", code)
		}
		if strings.Contains(stderr.String(), "ERROR:") {
			t.Errorf("stderr double-printed ERROR prefix: %q", stderr.String())
		}

		stderr.Reset()
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"flagged", "--help"}); code != 0 {
			t.Errorf("--help code = %d, want 0", code)
		}
	})

	t.Run("help, help subcommand, empty, and unknown", func(t *testing.T) {
		var sawHelpArg bool
		cmds := []Command{{
			Name:    "demo",
			Summary: "Demo command",
			Run: func(_ context.Context, _ Env, args []string) error {
				sawHelpArg = len(args) == 1 && args[0] == "--help"
				return flag.ErrHelp
			},
		}}

		var stdout, stderr bytes.Buffer
		if code := Run(t.Context(), Env{Stdout: &stdout, Stderr: &stderr}, cmds, []string{"help"}); code != 0 {
			t.Errorf("help code = %d, want 0", code)
		}
		if !strings.Contains(stdout.String(), "--repo-root") || !strings.Contains(stdout.String(), "Demo command") {
			t.Errorf("help output missing flags/commands: %q", stdout.String())
		}

		if code := Run(t.Context(), Env{Stdout: &stdout, Stderr: &stderr}, cmds, []string{"help", "demo"}); code != 0 || !sawHelpArg {
			t.Errorf("help demo: code=%d sawHelpArg=%v, want 0 and true", code, sawHelpArg)
		}

		stderr.Reset()
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, nil); code != 2 {
			t.Errorf("empty args code = %d, want 2", code)
		}

		stderr.Reset()
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"--bad-global"}); code != 2 {
			t.Errorf("bad global flag code = %d, want 2", code)
		}

		stderr.Reset()
		if code := Run(t.Context(), Env{Stderr: &stderr}, cmds, []string{"missing"}); code != 2 || !strings.Contains(stderr.String(), "unknown subcommand") {
			t.Errorf("unknown cmd: code=%d stderr=%q", code, stderr.String())
		}
	})
}
