// Package cli provides lightweight subcommand dispatch, flag parsing, and
// exit-code handling for homelabctl.
package cli

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"
	"text/tabwriter"

	"github.com/jackie/homelab/tools/internal/repo"
)

// ExitError signals a specific process exit code. When Err is nil, Run exits
// without printing an additional error line (useful when a wrapped subprocess
// or flag.FlagSet has already written diagnostics to stderr).
type ExitError struct {
	Code int
	Err  error
}

func (e *ExitError) Error() string {
	if e.Err != nil {
		return e.Err.Error()
	}
	return fmt.Sprintf("exit status %d", e.Code)
}

func (e *ExitError) Unwrap() error {
	return e.Err
}

// ExitCode returns the numeric process exit status.
func (e *ExitError) ExitCode() int {
	return e.Code
}

type exitCoder interface {
	error
	ExitCode() int
}

// Env carries shared runtime settings and standard streams for a subcommand.
type Env struct {
	RepoRoot string
	Stdin    io.Reader
	Stdout   io.Writer
	Stderr   io.Writer
}

// ResolveRepoRoot returns the homelab repository root from flags, environment,
// or upward directory search.
func (e Env) ResolveRepoRoot() (string, error) {
	return repo.ResolveRoot(e.RepoRoot)
}

// Command defines an independent homelabctl subcommand.
type Command struct {
	Name    string
	Summary string
	Run     func(ctx context.Context, env Env, args []string) error
}

// ParseFlags parses args with fs, returning flag.ErrHelp as-is (exit 0) and
// mapping parse errors to a silent exit code 2 because fs has already printed
// the diagnostic and usage to its configured output.
func ParseFlags(fs *flag.FlagSet, args []string) error {
	err := fs.Parse(args)
	if err == nil || errors.Is(err, flag.ErrHelp) {
		return err
	}
	return &ExitError{Code: 2}
}

// RegisterCAFileFlag registers a --ca-file flag that tracks whether the flag
// was explicitly supplied (allowing an empty string to force system CAs).
func RegisterCAFileFlag(fs *flag.FlagSet, usage string, value *string, specified *bool) {
	fs.Func("ca-file", usage, func(v string) error {
		*value = v
		*specified = true
		return nil
	})
}

// Run parses global flags, dispatches to the matching subcommand, and returns
// the process exit code.
func Run(ctx context.Context, env Env, commands []Command, args []string) int {
	if env.Stdin == nil {
		env.Stdin = os.Stdin
	}
	if env.Stdout == nil {
		env.Stdout = os.Stdout
	}
	if env.Stderr == nil {
		env.Stderr = os.Stderr
	}

	fs := flag.NewFlagSet("homelabctl", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)
	fs.StringVar(&env.RepoRoot, "repo-root", env.RepoRoot, "Path to homelab repository root (default: $HOMELAB_REPO_ROOT or upward search)")
	fs.Usage = func() {}

	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			printUsage(env.Stdout, commands)
			return 0
		}
		printUsage(env.Stderr, commands)
		return 2
	}

	rest := fs.Args()
	if len(rest) == 0 {
		printUsage(env.Stderr, commands)
		return 2
	}
	if rest[0] == "help" {
		if len(rest) == 1 {
			printUsage(env.Stdout, commands)
			return 0
		}
		if cmd, ok := findCommand(commands, rest[1]); ok {
			return handleError(env.Stderr, cmd.Run(ctx, env, []string{"--help"}))
		}
		fmt.Fprintf(env.Stderr, "ERROR: unknown subcommand %q\n\n", rest[1])
		printUsage(env.Stderr, commands)
		return 2
	}

	if cmd, ok := findCommand(commands, rest[0]); ok {
		return handleError(env.Stderr, cmd.Run(ctx, env, rest[1:]))
	}

	fmt.Fprintf(env.Stderr, "ERROR: unknown subcommand %q\n\n", rest[0])
	printUsage(env.Stderr, commands)
	return 2
}

func findCommand(commands []Command, name string) (Command, bool) {
	for _, cmd := range commands {
		if cmd.Name == name {
			return cmd, true
		}
	}
	return Command{}, false
}

func handleError(stderr io.Writer, err error) int {
	if err == nil || errors.Is(err, flag.ErrHelp) {
		return 0
	}
	if exitErr, ok := errors.AsType[*ExitError](err); ok {
		if exitErr.Err != nil {
			fmt.Fprintf(stderr, "ERROR: %v\n", exitErr.Err)
		}
		return exitErr.Code
	}
	if ec, ok := errors.AsType[exitCoder](err); ok {
		return ec.ExitCode()
	}
	fmt.Fprintf(stderr, "ERROR: %v\n", err)
	return 1
}

func printUsage(w io.Writer, commands []Command) {
	fmt.Fprintln(w, "Usage: homelabctl [--repo-root <dir>] <command> [args...]")
	fmt.Fprintln(w)
	fmt.Fprintln(w, "Global flags:")
	fmt.Fprintln(w, "  --repo-root string  Path to homelab repository root (default: $HOMELAB_REPO_ROOT or upward search)")
	fmt.Fprintln(w)
	fmt.Fprintln(w, "Commands:")
	tw := tabwriter.NewWriter(w, 0, 0, 2, ' ', 0)
	for _, cmd := range commands {
		fmt.Fprintf(tw, "  %s\t%s\n", cmd.Name, strings.TrimSpace(cmd.Summary))
	}
	_ = tw.Flush()
	fmt.Fprintln(w)
	fmt.Fprintln(w, "Run 'homelabctl <command> --help' for command-specific flags.")
}
