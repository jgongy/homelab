// Package proc provides shared environment helpers and signal-safe subprocess
// execution for homelabctl.
package proc

import (
	"context"
	"errors"
	"fmt"
	"io"
	"maps"
	"os"
	"os/exec"
	"os/signal"
	"slices"
	"strings"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

// ExitCodeError represents a child process that exited with a non-zero status
// or was terminated by a signal. Callers that inspect ExitCode() can propagate
// the exact exit code without printing a duplicate error message.
type ExitCodeError struct {
	Code int
}

func (e *ExitCodeError) Error() string {
	return fmt.Sprintf("exit status %d", e.Code)
}

// ExitCode returns the numeric process exit status.
func (e *ExitCodeError) ExitCode() int {
	return e.Code
}

// EnvOrDefault returns the trimmed value of environment variable key, or
// fallback when key is unset or blank.
func EnvOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

// MergeEnv returns a copy of environ with every key in updates replaced (and
// deduplicated) or appended in deterministic key order.
func MergeEnv(environ []string, updates map[string]string) []string {
	out := make([]string, 0, len(environ)+len(updates))
	seen := make(map[string]bool, len(updates))
	for _, entry := range environ {
		key, _, ok := strings.Cut(entry, "=")
		if ok {
			if val, replace := updates[key]; replace {
				if !seen[key] {
					out = append(out, key+"="+val)
					seen[key] = true
				}
				continue
			}
		}
		out = append(out, entry)
	}
	for _, k := range slices.Sorted(maps.Keys(updates)) {
		if !seen[k] {
			out = append(out, k+"="+updates[k])
		}
	}
	return out
}

// Exec replaces the current process image with argv using env.
func Exec(argv, env []string) error {
	if len(argv) == 0 {
		return errors.New("command is required")
	}
	binPath, err := exec.LookPath(argv[0])
	if err != nil {
		return fmt.Errorf("finding %s on PATH: %w", argv[0], err)
	}
	if err := unix.Exec(binPath, argv, env); err != nil {
		return fmt.Errorf("executing %s: %w", argv[0], err)
	}
	return nil
}

// Run executes argv as a child process, forwarding SIGINT, SIGTERM, and SIGHUP
// gracefully with a 5-second shutdown window, and returns *ExitCodeError for
// non-zero or signal-terminated exits.
func Run(ctx context.Context, stdin io.Reader, stdout, stderr io.Writer, env, argv []string) error {
	if len(argv) == 0 {
		return errors.New("command is required")
	}

	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	cmd.Stdin = stdin
	cmd.Stdout = stdout
	cmd.Stderr = stderr
	cmd.Env = env
	cmd.WaitDelay = 5 * time.Second
	cmd.Cancel = func() error {
		return cmd.Process.Signal(syscall.SIGTERM)
	}

	sigCh := make(chan os.Signal, 2)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM, syscall.SIGHUP)
	defer signal.Stop(sigCh)

	if err := cmd.Start(); err != nil {
		return fmt.Errorf("starting %s: %w", argv[0], err)
	}

	waitCh := make(chan error, 1)
	go func() {
		waitCh <- cmd.Wait()
	}()

	var caught os.Signal
	var waitErr error
	select {
	case waitErr = <-waitCh:
	case sig := <-sigCh:
		caught = sig
		_ = cmd.Process.Signal(sig)
		select {
		case waitErr = <-waitCh:
		case <-time.After(5 * time.Second):
			_ = cmd.Process.Kill()
			waitErr = <-waitCh
		}
	}

	if caught != nil {
		if s, ok := caught.(syscall.Signal); ok {
			return &ExitCodeError{Code: 128 + int(s)}
		}
	}
	if waitErr != nil {
		if exitErr, ok := errors.AsType[*exec.ExitError](waitErr); ok {
			if ws, ok := exitErr.Sys().(syscall.WaitStatus); ok && ws.Signaled() {
				return &ExitCodeError{Code: 128 + int(ws.Signal())}
			}
			return &ExitCodeError{Code: exitErr.ExitCode()}
		}
		return waitErr
	}
	return nil
}
