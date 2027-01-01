// Package tofu implements the "homelabctl tofu" subcommand wrapping OpenTofu
// with OCI S3 remote state credentials, PBKDF2/AES-GCM TF_ENCRYPTION, and
// remote encrypted state verification.
package tofu

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/omni"
	"github.com/jackie/homelab/tools/internal/repo"
)

var offlineSubcommands = map[string]bool{
	"fmt":      true,
	"validate": true,
	"version":  true,
	"help":     true,
}

var plaintextStateKeys = []string{"resources", "outputs", "version", "terraform_version"}

type backendConfig struct {
	Namespace            string `json:"namespace"`
	Region               string `json:"region"`
	Bucket               string `json:"bucket"`
	AccessKeyID          string `json:"access_key_id"`
	SecretAccessKey      string `json:"secret_access_key"`
	EncryptionPassphrase string `json:"encryption_passphrase"`
}

func (c backendConfig) validate(sourcePath string) error {
	required := []struct {
		name string
		val  string
	}{
		{"namespace", c.Namespace},
		{"region", c.Region},
		{"bucket", c.Bucket},
		{"access_key_id", c.AccessKeyID},
		{"secret_access_key", c.SecretAccessKey},
		{"encryption_passphrase", c.EncryptionPassphrase},
	}
	for _, field := range required {
		if field.val == "" {
			return fmt.Errorf("missing or empty key %q in %s", field.name, sourcePath)
		}
	}
	return nil
}

func (c backendConfig) s3Host() string {
	return fmt.Sprintf("%s.compat.objectstorage.%s.oraclecloud.com", c.Namespace, c.Region)
}

func (c backendConfig) s3Endpoint() string {
	return "https://" + c.s3Host()
}

// Command returns the tofu subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "tofu",
		Summary: "Run OpenTofu with OCI S3 backend credentials, TF_ENCRYPTION, or remote state checks",
		Run:     run,
	}
}

type parsedArgs struct {
	migrateUnencrypted bool
	verifyKey          string
	hasVerifyKey       bool
	tofuArgs           []string
}

func parseWrapperArgs(args []string) (parsedArgs, error) {
	var parsed parsedArgs
	for i := 0; i < len(args); i++ {
		switch args[i] {
		case "--migrate-unencrypted":
			parsed.migrateUnencrypted = true
		case "--verify-remote-encrypted":
			if i+1 >= len(args) {
				return parsedArgs{}, &cli.ExitError{
					Code: 2,
					Err:  fmt.Errorf("--verify-remote-encrypted requires <object-key>"),
				}
			}
			parsed.hasVerifyKey = true
			parsed.verifyKey = args[i+1]
			i++
		default:
			parsed.tofuArgs = append(parsed.tofuArgs, args[i])
		}
	}
	if parsed.hasVerifyKey && len(parsed.tofuArgs) > 0 {
		return parsedArgs{}, &cli.ExitError{
			Code: 2,
			Err:  fmt.Errorf("unexpected arguments with --verify-remote-encrypted: %v", parsed.tofuArgs),
		}
	}
	return parsed, nil
}

func findSubcommand(args []string) (string, int) {
	for i := 0; i < len(args); i++ {
		arg := args[i]
		if arg == "--" {
			if i+1 < len(args) {
				return args[i+1], i + 1
			}
			return "", -1
		}
		if arg == "-chdir" {
			i++
			continue
		}
		if strings.HasPrefix(arg, "-") {
			continue
		}
		return arg, i
	}
	return "", -1
}

func isOfflineCommand(args []string, subcmd string, subcmdIdx int) bool {
	if subcmd == "" {
		return true
	}
	if offlineSubcommands[subcmd] {
		return true
	}
	if subcmd == "providers" && subcmdIdx >= 0 && subcmdIdx+1 < len(args) {
		return args[subcmdIdx+1] == "lock"
	}
	return false
}

func buildTFEncryption(passphrase string, migrateUnencrypted bool) (string, error) {
	quoted, err := json.Marshal(passphrase)
	if err != nil {
		return "", fmt.Errorf("encoding encryption passphrase: %w", err)
	}
	var b strings.Builder
	fmt.Fprintf(&b, "key_provider \"pbkdf2\" \"oci_passphrase\" {\n")
	fmt.Fprintf(&b, "  passphrase    = %s\n", quoted)
	fmt.Fprintf(&b, "  key_length    = 32\n")
	fmt.Fprintf(&b, "  iterations    = 600000\n")
	fmt.Fprintf(&b, "  hash_function = \"sha512\"\n")
	fmt.Fprintf(&b, "}\n")
	fmt.Fprintf(&b, "method \"aes_gcm\" \"oci_state\" {\n")
	fmt.Fprintf(&b, "  keys = key_provider.pbkdf2.oci_passphrase\n")
	fmt.Fprintf(&b, "}\n")

	if migrateUnencrypted {
		b.WriteString("method \"unencrypted\" \"migrate\" {}\n")
		b.WriteString("state {\n")
		b.WriteString("  method = method.aes_gcm.oci_state\n")
		b.WriteString("  fallback {\n")
		b.WriteString("    method = method.unencrypted.migrate\n")
		b.WriteString("  }\n")
		b.WriteString("}\n")
		b.WriteString("plan {\n")
		b.WriteString("  method = method.aes_gcm.oci_state\n")
		b.WriteString("  fallback {\n")
		b.WriteString("    method = method.unencrypted.migrate\n")
		b.WriteString("  }\n")
		b.WriteString("}\n")
		return b.String(), nil
	}

	b.WriteString("state {\n")
	b.WriteString("  method   = method.aes_gcm.oci_state\n")
	b.WriteString("  enforced = true\n")
	b.WriteString("}\n")
	b.WriteString("plan {\n")
	b.WriteString("  method   = method.aes_gcm.oci_state\n")
	b.WriteString("  enforced = true\n")
	b.WriteString("}\n")
	return b.String(), nil
}

func injectInitBackendConfig(args []string, subcmdIdx int, cfg backendConfig) []string {
	afterInit := args[subcmdIdx+1:]
	if slices.Contains(afterInit, "-backend=false") {
		return args
	}

	var hasBucket, hasRegion bool
	for _, arg := range args {
		if strings.HasPrefix(arg, "-backend-config=bucket=") {
			hasBucket = true
		}
		if strings.HasPrefix(arg, "-backend-config=region=") {
			hasRegion = true
		}
	}

	var extra []string
	if !hasBucket {
		extra = append(extra, "-backend-config=bucket="+cfg.Bucket)
	}
	if !hasRegion {
		extra = append(extra, "-backend-config=region="+cfg.Region)
	}
	if len(extra) == 0 {
		return args
	}

	out := make([]string, 0, len(args)+len(extra))
	out = append(out, args[:subcmdIdx+1]...)
	out = append(out, extra...)
	out = append(out, afterInit...)
	return out
}

func buildTofuEnv(baseEnv []string, cfg backendConfig, migrateUnencrypted bool) ([]string, error) {
	tfEnc, err := buildTFEncryption(cfg.EncryptionPassphrase, migrateUnencrypted)
	if err != nil {
		return nil, err
	}

	updates := map[string]string{
		"AWS_ACCESS_KEY_ID":                cfg.AccessKeyID,
		"AWS_SECRET_ACCESS_KEY":            cfg.SecretAccessKey,
		"AWS_REGION":                       cfg.Region,
		"AWS_ENDPOINT_URL_S3":              cfg.s3Endpoint(),
		"AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
		"AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
		"TF_ENCRYPTION":                    tfEnc,
	}

	if !hasNonEmptyEnv(baseEnv, "INCUS_CONF") {
		if incusDir := findIncusConfigDir(); incusDir != "" {
			updates["INCUS_CONF"] = incusDir
		}
	}
	return omni.MergeEnv(baseEnv, updates), nil
}

func hasNonEmptyEnv(environ []string, name string) bool {
	prefix := name + "="
	for _, entry := range environ {
		if val, ok := strings.CutPrefix(entry, prefix); ok && strings.TrimSpace(val) != "" {
			return true
		}
	}
	return false
}

func findIncusConfigDir() string {
	var candidates []string
	if cfgDir, err := os.UserConfigDir(); err == nil && cfgDir != "" {
		candidates = append(candidates, filepath.Join(cfgDir, "incus"))
	}
	if home, err := os.UserHomeDir(); err == nil && home != "" {
		candidates = append(candidates, filepath.Join(home, ".config", "incus"))
	}
	for _, dir := range candidates {
		if info, err := os.Stat(dir); err == nil && info.IsDir() {
			return dir
		}
	}
	return ""
}

func loadBackendConfig(ctx context.Context, env cli.Env) (backendConfig, error) {
	root, err := env.ResolveRepoRoot()
	if err != nil {
		return backendConfig{}, err
	}
	path := filepath.Join(root, repo.StateBackendRelPath)
	var cfg backendConfig
	if err := repo.DecryptSOPSJSON(ctx, path, &cfg); err != nil {
		return backendConfig{}, err
	}
	if err := cfg.validate(path); err != nil {
		return backendConfig{}, err
	}
	return cfg, nil
}

func run(ctx context.Context, env cli.Env, args []string) error {
	parsed, err := parseWrapperArgs(args)
	if err != nil {
		return err
	}

	if parsed.hasVerifyKey {
		cfg, err := loadBackendConfig(ctx, env)
		if err != nil {
			return err
		}
		httpClient := &http.Client{Timeout: 30 * time.Second}
		return verifyRemoteEncrypted(ctx, httpClient, cfg.s3Endpoint(), cfg.s3Host(), cfg, parsed.verifyKey, time.Now().UTC(), env.Stdout)
	}

	subcmd, subcmdIdx := findSubcommand(parsed.tofuArgs)
	if isOfflineCommand(parsed.tofuArgs, subcmd, subcmdIdx) {
		return execTofu(ctx, env, parsed.tofuArgs, nil)
	}

	cfg, err := loadBackendConfig(ctx, env)
	if err != nil {
		return err
	}
	childEnv, err := buildTofuEnv(os.Environ(), cfg, parsed.migrateUnencrypted)
	if err != nil {
		return err
	}
	finalArgs := parsed.tofuArgs
	if subcmd == "init" && subcmdIdx >= 0 {
		finalArgs = injectInitBackendConfig(parsed.tofuArgs, subcmdIdx, cfg)
	}
	return execTofu(ctx, env, finalArgs, childEnv)
}

func execTofu(ctx context.Context, env cli.Env, args []string, childEnv []string) error {
	cmd := exec.CommandContext(ctx, "tofu", args...)
	cmd.Stdin = env.Stdin
	cmd.Stdout = env.Stdout
	cmd.Stderr = env.Stderr
	if childEnv != nil {
		cmd.Env = childEnv
	}
	if err := cmd.Run(); err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			return &cli.ExitError{Code: exitErr.ExitCode()}
		}
		return fmt.Errorf("running tofu: %w", err)
	}
	return nil
}

func verifyRemoteStateDocument(objectKey string, body []byte, stdout io.Writer) error {
	var doc map[string]any
	if err := json.Unmarshal(body, &doc); err != nil {
		return fmt.Errorf("%s: invalid JSON (%w)", objectKey, err)
	}
	if doc == nil {
		return fmt.Errorf("%s: remote object is not a JSON object", objectKey)
	}

	var leaked []string
	for _, k := range plaintextStateKeys {
		if _, ok := doc[k]; ok {
			leaked = append(leaked, k)
		}
	}
	if len(leaked) > 0 {
		return fmt.Errorf("%s: found plaintext state keys %v", objectKey, leaked)
	}

	encData, _ := doc["encrypted_data"].(string)
	encVer, hasEncVer := doc["encryption_version"]
	meta, _ := doc["meta"].(map[string]any)
	_, hasPBKDF2 := meta["key_provider.pbkdf2.oci_passphrase"]
	if encData == "" || !hasEncVer || encVer == nil || encVer == "" || !hasPBKDF2 {
		return fmt.Errorf("%s: missing OpenTofu PBKDF2/AES-GCM encryption envelope", objectKey)
	}

	fmt.Fprintf(stdout, "OK %s: %d bytes, encryption_version=%v\n", objectKey, len(body), encVer)
	return nil
}
