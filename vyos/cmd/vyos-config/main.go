// Command vyos-config renders, lints, and diffs declarative VyOS router configurations.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/diff"
	"github.com/jackie/homelab/vyos/internal/lint"
	"github.com/jackie/homelab/vyos/internal/render"
)

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintf(os.Stderr, "ERROR: %v\n", err)
		os.Exit(1)
	}
}

func run(args []string) error {
	if len(args) == 0 {
		return fmt.Errorf("usage: vyos-config <render|lint|diff> [flags]")
	}
	switch args[0] {
	case "render":
		return runRender(args[1:])
	case "lint":
		return runLint(args[1:])
	case "diff":
		return runDiff(args[1:])
	default:
		return fmt.Errorf("unknown subcommand %q (expected render, lint, or diff)", args[0])
	}
}

func runLint(args []string) error {
	fs := flag.NewFlagSet("lint", flag.ContinueOnError)
	configDir := fs.String("config-dir", "config", "VyOS YAML configuration directory")
	if err := fs.Parse(args); err != nil {
		return err
	}
	cfg, err := config.Load(*configDir)
	if err != nil {
		return err
	}
	errs := lint.Lint(cfg)
	if len(errs) > 0 {
		for _, e := range errs {
			fmt.Fprintf(os.Stderr, "ERROR: %s\n", e)
		}
		return fmt.Errorf("validation failed with %d error(s)", len(errs))
	}
	fmt.Printf("OK: validated %d hosts with 0 errors.\n", cfg.Nodes.Len())
	return nil
}

func runRender(args []string) error {
	fs := flag.NewFlagSet("render", flag.ContinueOnError)
	configDir := fs.String("config-dir", "config", "VyOS YAML configuration directory")
	hostName := fs.String("host", "", "Target VyOS hostname")
	section := fs.String("section", "base", "Section: non-firewall, firewall, base, secrets, or all")
	format := fs.String("format", "text", "Output format: text or json")
	sshPubKeyFile := fs.String("ssh-pubkey-file", "", "Path to admin SSH public key file")
	dummySSH := fs.Bool("dummy-ssh-pubkey", false, "Use deterministic dummy SSH public key")
	dummySecrets := fs.Bool("dummy-secrets", false, "Use synthetic secrets")
	secretsStdin := fs.Bool("secrets-stdin", false, "Read decrypted secrets YAML from stdin")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *hostName == "" {
		return fmt.Errorf("render requires --host")
	}

	cfg, err := config.Load(*configDir)
	if err != nil {
		return err
	}
	var secrets *config.SecretsConfig
	if *secretsStdin {
		raw, err := io.ReadAll(os.Stdin)
		if err != nil {
			return fmt.Errorf("reading secrets from stdin: %w", err)
		}
		decoded, err := config.DecodeStrictBytes[config.SecretsConfig](raw)
		if err != nil {
			return fmt.Errorf("decoding secrets from stdin: %w", err)
		}
		secrets = &decoded
	}

	useDummySSH := *dummySSH
	if !useDummySSH {
		keyPath := *sshPubKeyFile
		if keyPath == "" {
			keyPath, err = config.ExpandUserPath(cfg.System.SSH.PublicKeyFile)
			if err != nil {
				return err
			}
		}
		if _, statErr := os.Stat(keyPath); os.IsNotExist(statErr) {
			useDummySSH = true
		}
	}

	host, err := config.BuildHostContext(cfg, *hostName, config.HostOptions{
		Secrets:        secrets,
		DummySecrets:   *dummySecrets,
		SSHPubKeyFile:  *sshPubKeyFile,
		DummySSHPubKey: useDummySSH,
	})
	if err != nil {
		return err
	}
	lines, err := render.Section(cfg, host, *section)
	if err != nil {
		return err
	}
	return outputLines(lines, *format)
}

func runDiff(args []string) error {
	fs := flag.NewFlagSet("diff", flag.ContinueOnError)
	configDir := fs.String("config-dir", "config", "VyOS YAML configuration directory")
	hostName := fs.String("host", "", "Target VyOS hostname")
	section := fs.String("section", "", "Section: base or secrets")
	format := fs.String("format", "text", "Output format: text or json")
	runningStdin := fs.Bool("running-stdin", false, "Read running VyOS set commands from stdin")
	stdinJSON := fs.Bool("stdin-json", false, "Read JSON {running, secrets} payload from stdin")
	sshPubKeyFile := fs.String("ssh-pubkey-file", "", "Path to admin SSH public key file")
	dummySSH := fs.Bool("dummy-ssh-pubkey", false, "Use deterministic dummy SSH public key")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if *hostName == "" || (*section != "base" && *section != "secrets") {
		return fmt.Errorf("diff requires --host and --section (base or secrets)")
	}

	cfg, err := config.Load(*configDir)
	if err != nil {
		return err
	}
	runningText, secrets, err := readDiffInput(*runningStdin, *stdinJSON)
	if err != nil {
		return err
	}

	host, err := config.BuildHostContext(cfg, *hostName, config.HostOptions{
		Secrets:        secrets,
		SSHPubKeyFile:  *sshPubKeyFile,
		DummySSHPubKey: *dummySSH,
	})
	if err != nil {
		return err
	}
	desired, err := render.Section(cfg, host, *section)
	if err != nil {
		return err
	}
	diffLines, err := diff.Compute(strings.Split(runningText, "\n"), desired, *section)
	if err != nil {
		return err
	}
	return outputLines(diffLines, *format)
}

func readDiffInput(runningStdin, stdinJSON bool) (string, *config.SecretsConfig, error) {
	if stdinJSON {
		raw, err := io.ReadAll(os.Stdin)
		if err != nil {
			return "", nil, fmt.Errorf("reading JSON from stdin: %w", err)
		}
		var payload struct {
			Running string          `json:"running"`
			Secrets json.RawMessage `json:"secrets"`
		}
		if err := json.Unmarshal(raw, &payload); err != nil {
			return "", nil, fmt.Errorf("decoding stdin JSON: %w", err)
		}
		secrets, err := decodeRawSecrets(payload.Secrets)
		if err != nil {
			return "", nil, err
		}
		return payload.Running, secrets, nil
	}
	if runningStdin {
		raw, err := io.ReadAll(os.Stdin)
		if err != nil {
			return "", nil, fmt.Errorf("reading running config from stdin: %w", err)
		}
		return string(raw), nil, nil
	}
	return "", nil, fmt.Errorf("diff requires --running-stdin or --stdin-json")
}

func decodeRawSecrets(raw json.RawMessage) (*config.SecretsConfig, error) {
	trimmed := bytes.TrimSpace(raw)
	if len(trimmed) == 0 || bytes.Equal(trimmed, []byte("null")) {
		return nil, nil
	}
	var yamlBytes []byte
	if trimmed[0] == '"' {
		var secretStr string
		if err := json.Unmarshal(trimmed, &secretStr); err != nil {
			return nil, fmt.Errorf("decoding secrets JSON string: %w", err)
		}
		yamlBytes = []byte(secretStr)
	} else {
		yamlBytes = trimmed
	}
	decoded, err := config.DecodeStrictBytes[config.SecretsConfig](yamlBytes)
	if err != nil {
		return nil, fmt.Errorf("decoding secrets YAML: %w", err)
	}
	return &decoded, nil
}

func outputLines(lines []string, format string) error {
	switch format {
	case "json":
		if lines == nil {
			lines = []string{}
		}
		enc := json.NewEncoder(os.Stdout)
		enc.SetEscapeHTML(false)
		return enc.Encode(lines)
	case "text":
		for _, line := range lines {
			fmt.Println(line)
		}
		return nil
	default:
		return fmt.Errorf("unsupported format %q (expected text or json)", format)
	}
}
