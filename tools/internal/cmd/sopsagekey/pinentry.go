package sopsagekey

import (
	"bufio"
	"bytes"
	"context"
	"encoding/hex"
	"fmt"
	"os"
	"os/exec"
	"strings"
)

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
	return "", fmt.Errorf("could not locate pinentry-mac or pinentry (set PINENTRY_BIN)")
}

func assuanEscape(text string) string {
	r := strings.NewReplacer("%", "%25", "\r", "%0D", "\n", "%0A")
	return r.Replace(text)
}

func assuanUnescape(text string) ([]byte, error) {
	out := make([]byte, 0, len(text))
	for i := 0; i < len(text); i++ {
		if text[i] == '%' && i+2 < len(text) {
			decoded, err := hex.DecodeString(text[i+1 : i+3])
			if err == nil && len(decoded) == 1 {
				out = append(out, decoded[0])
				i += 2
				continue
			}
		}
		out = append(out, text[i])
	}
	return out, nil
}

// promptPinentry requests the age passphrase via pinentry over the Assuan
// protocol. It returns (passphrase, cancelled, err). Callers should clear the
// returned slice once used.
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
	greeting, err := reader.ReadString('\n')
	if err != nil {
		_ = cmd.Process.Kill()
		return nil, false, fmt.Errorf("reading pinentry greeting: %w", err)
	}
	if !strings.HasPrefix(greeting, "OK") {
		_ = cmd.Process.Kill()
		return nil, false, fmt.Errorf("unexpected pinentry greeting: %q", strings.TrimSpace(greeting))
	}

	send := func(line string) ([]string, error) {
		if _, err := fmt.Fprintln(stdin, line); err != nil {
			return nil, fmt.Errorf("writing to pinentry: %w", err)
		}
		var lines []string
		for {
			resp, err := reader.ReadString('\n')
			if err != nil {
				return nil, fmt.Errorf("pinentry closed stdout unexpectedly: %w", err)
			}
			trimmed := strings.TrimRight(resp, "\r\n")
			lines = append(lines, trimmed)
			if trimmed == "OK" || strings.HasPrefix(trimmed, "OK ") || strings.HasPrefix(trimmed, "ERR ") {
				return lines, nil
			}
		}
	}

	setup := []string{
		"SETTITLE SOPS Age Key",
		"SETDESC " + assuanEscape("Enter passphrase to unlock ~/.config/sops/age/keys.txt.age in RAM"),
		"SETPROMPT Passphrase:",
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
	_, _ = send("BYE")
	if err != nil {
		return nil, false, err
	}
	if len(resp) == 0 {
		return nil, true, nil
	}
	last := resp[len(resp)-1]
	if strings.HasPrefix(last, "ERR ") {
		return nil, true, nil
	}

	var secret bytes.Buffer
	for _, line := range resp {
		if payload, ok := strings.CutPrefix(line, "D "); ok {
			chunk, err := assuanUnescape(payload)
			if err != nil {
				clear(secret.Bytes())
				return nil, false, err
			}
			secret.Write(chunk)
			clear(chunk)
		}
	}
	out := make([]byte, secret.Len())
	copy(out, secret.Bytes())
	clear(secret.Bytes())
	return out, false, nil
}
