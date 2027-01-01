package proc

import (
	"bytes"
	"errors"
	"os"
	"testing"

	"github.com/google/go-cmp/cmp"
)

func TestMergeEnvReplacesDeduplicatesAndSortsAppends(t *testing.T) {
	base := []string{"PATH=/usr/bin", "FOO=first", "FOO=second", "KEEP=1"}
	got := MergeEnv(base, map[string]string{
		"FOO":   "updated",
		"Z_KEY": "z",
		"A_KEY": "a",
	})
	want := []string{"PATH=/usr/bin", "FOO=updated", "KEEP=1", "A_KEY=a", "Z_KEY=z"}
	if diff := cmp.Diff(want, got); diff != "" {
		t.Errorf("MergeEnv mismatch (-want +got):\n%s", diff)
	}
}

func TestEnvOrDefault(t *testing.T) {
	t.Setenv("PROC_TEST_ENV", "  value  ")
	if got := EnvOrDefault("PROC_TEST_ENV", "fallback"); got != "value" {
		t.Errorf("EnvOrDefault(set) = %q, want value", got)
	}
	t.Setenv("PROC_TEST_ENV", "   ")
	if got := EnvOrDefault("PROC_TEST_ENV", "fallback"); got != "fallback" {
		t.Errorf("EnvOrDefault(blank) = %q, want fallback", got)
	}
}

func TestRunExitCodesAndSignaledChild(t *testing.T) {
	t.Run("success captures stdout", func(t *testing.T) {
		var stdout, stderr bytes.Buffer
		err := Run(t.Context(), nil, &stdout, &stderr, os.Environ(), []string{"sh", "-c", "printf ok"})
		if err != nil {
			t.Fatalf("Run: %v", err)
		}
		if stdout.String() != "ok" {
			t.Errorf("stdout = %q, want ok", stdout.String())
		}
	})

	t.Run("non-zero exit code preserved", func(t *testing.T) {
		err := Run(t.Context(), nil, nil, nil, os.Environ(), []string{"sh", "-c", "exit 7"})
		ec, ok := errors.AsType[*ExitCodeError](err)
		if !ok {
			t.Fatalf("err = %T (%v), want *ExitCodeError", err, err)
		}
		if ec.ExitCode() != 7 {
			t.Errorf("ExitCode() = %d, want 7", ec.ExitCode())
		}
	})

	t.Run("signaled child reports 128 + signal", func(t *testing.T) {
		err := Run(t.Context(), nil, nil, nil, os.Environ(), []string{"sh", "-c", "kill -TERM $$"})
		ec, ok := errors.AsType[*ExitCodeError](err)
		if !ok {
			t.Fatalf("err = %T (%v), want *ExitCodeError", err, err)
		}
		if ec.ExitCode() != 143 {
			t.Errorf("ExitCode() = %d, want 143 (128+SIGTERM)", ec.ExitCode())
		}
	})
}
