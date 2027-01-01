package sopsagekey

import (
	"bufio"
	"bytes"
	"context"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
)

var assuanEscaper = strings.NewReplacer("%", "%25", "\r", "%0D", "\n", "%0A")

func resolvePinentryBin() (string, error) {
	if envBin := strings.TrimSpace(os.Getenv("PINENTRY_BIN")); envBin != "" {
		return envBin, nil
	}
	for _, candidate := range []string{"pinentry-mac", "pinentry"} {
		if path, err := exec.LookPath(candidate); err == nil {
			return path, nil
		}
	}
	const homebrewPinentry = "/opt/homebrew/bin/pinentry-mac"
	if _, err := os.Stat(homebrewPinentry); err == nil {
		return homebrewPinentry, nil
	}
	return "", errors.New("could not locate pinentry-mac or pinentry (set PINENTRY_BIN)")
}

func assuanEscape(text string) string {
	return assuanEscaper.Replace(text)
}

func assuanUnescape(src []byte) []byte {
	out := make([]byte, 0, len(src))
	var decoded [1]byte
	for i := 0; i < len(src); i++ {
		if src[i] == '%' && i+2 < len(src) {
			if n, err := hex.Decode(decoded[:], src[i+1:i+3]); err == nil && n == 1 {
				out = append(out, decoded[0])
				i += 2
				continue
			}
		}
		out = append(out, src[i])
	}
	return out
}

func isPinentryCancel(errLine []byte) bool {
	lower := strings.ToLower(string(errLine))
	// 83886179 is GPG_ERR_CANCELED from libgpg-error.
	return strings.Contains(lower, "83886179") || strings.Contains(lower, "cancel")
}

// promptPinentry requests the age passphrase via pinentry over the Assuan
// protocol, keeping passphrase bytes in mutable slices so they can be wiped.
// It returns (passphrase, cancelled, err).
func promptPinentry(ctx context.Context, binPath, errorMsg string) ([]byte, bool, error) {
	if binPath == "" {
		var err error
		binPath, err = resolvePinentryBin()
		if err != nil {
			return nil, false, err
		}
	}

	cmd := exec.CommandContext(ctx, binPath, "--no-global-grab")
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, false, fmt.Errorf("opening pinentry stdin: %w", err)
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, false, fmt.Errorf("opening pinentry stdout: %w", err)
	}
	cmd.Stderr = nil

	if err := cmd.Start(); err != nil {
		return nil, false, fmt.Errorf("starting %s: %w", binPath, err)
	}
	defer func() {
		_ = stdin.Close()
		_ = cmd.Wait()
	}()

	reader := bufio.NewReader(stdout)
	greeting, err := reader.ReadBytes('\n')
	if err != nil {
		_ = cmd.Process.Kill()
		return nil, false, fmt.Errorf("reading pinentry greeting: %w", err)
	}
	if !bytes.HasPrefix(greeting, []byte("OK")) {
		_ = cmd.Process.Kill()
		return nil, false, fmt.Errorf("unexpected pinentry greeting: %q", strings.TrimSpace(string(greeting)))
	}

	send := func(line string) ([][]byte, error) {
		if _, err := fmt.Fprintln(stdin, line); err != nil {
			return nil, fmt.Errorf("writing to pinentry: %w", err)
		}
		var lines [][]byte
		for {
			resp, err := reader.ReadBytes('\n')
			if err != nil {
				for _, l := range lines {
					clear(l)
				}
				return nil, fmt.Errorf("pinentry closed stdout unexpectedly: %w", err)
			}
			trimmed := bytes.TrimRight(resp, "\r\n")
			lines = append(lines, trimmed)
			if bytes.Equal(trimmed, []byte("OK")) || bytes.HasPrefix(trimmed, []byte("OK ")) || bytes.HasPrefix(trimmed, []byte("ERR ")) {
				return lines, nil
			}
		}
	}

	setup := []string{
		"SETTITLE SOPS Age Key",
		"SETDESC " + assuanEscape("Enter passphrase to unlock ~/.config/sops/age/keys.txt.age in RAM"),
		"SETPROMPT Passphrase:",
	}
	if tty := strings.TrimSpace(os.Getenv("GPG_TTY")); tty != "" {
		setup = append(setup, "OPTION ttyname="+assuanEscape(tty))
	}
	if term := strings.TrimSpace(os.Getenv("TERM")); term != "" {
		setup = append(setup, "OPTION ttytype="+assuanEscape(term))
	}
	if errorMsg != "" {
		setup = append(setup, "SETERROR "+assuanEscape(errorMsg))
	}
	for _, line := range setup {
		if _, err := send(line); err != nil {
			return nil, false, err
		}
	}

	resp, err := send("GETPIN")
	defer func() {
		for _, l := range resp {
			clear(l)
		}
	}()
	_, _ = send("BYE")
	if err != nil {
		return nil, false, err
	}

	last := resp[len(resp)-1]
	if bytes.HasPrefix(last, []byte("ERR ")) {
		if isPinentryCancel(last) {
			return nil, true, nil
		}
		return nil, false, fmt.Errorf("pinentry failed: %s", strings.TrimSpace(string(last)))
	}

	var secret bytes.Buffer
	defer func() {
		clear(secret.Bytes())
	}()
	for _, line := range resp {
		if payload, ok := bytes.CutPrefix(line, []byte("D ")); ok {
			chunk := assuanUnescape(payload)
			secret.Write(chunk)
			clear(chunk)
		}
	}
	out := make([]byte, secret.Len())
	copy(out, secret.Bytes())
	return out, false, nil
}
