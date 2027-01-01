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
	"path/filepath"
	"strings"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"github.com/jackie/homelab/tools/internal/proc"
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
		arg := args[i]
		switch {
		case arg == "--migrate-unencrypted":
			parsed.migrateUnencrypted = true
		case arg == "--verify-remote-encrypted":
			if i+1 >= len(args) {
				return parsedArgs{}, &cli.ExitError{
					Code: 2,
					Err:  errors.New("--verify-remote-encrypted requires <object-key>"),
				}
			}
			parsed.hasVerifyKey = true
			parsed.verifyKey = args[i+1]
			i++
		case strings.HasPrefix(arg, "--verify-remote-encrypted="):
			parsed.hasVerifyKey = true
			parsed.verifyKey = strings.TrimPrefix(arg, "--verify-remote-encrypted=")
		default:
			parsed.tofuArgs = append(parsed.tofuArgs, arg)
		}
	}
	if parsed.hasVerifyKey {
		if strings.TrimLeft(parsed.verifyKey, "/") == "" {
			return parsedArgs{}, &cli.ExitError{
				Code: 2,
				Err:  errors.New("--verify-remote-encrypted requires a non-empty <object-key>"),
			}
		}
		if len(parsed.tofuArgs) > 0 {
			return parsedArgs{}, &cli.ExitError{
				Code: 2,
				Err:  fmt.Errorf("unexpected arguments with --verify-remote-encrypted: %v", parsed.tofuArgs),
			}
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

// hclQuote encodes s as a double-quoted HCL2 literal string, escaping both
// string escape sequences and HCL template interpolation markers (${ and %{).
func hclQuote(s string) string {
	var b strings.Builder
	b.WriteByte('"')
	for i := 0; i < len(s); i++ {
		c := s[i]
		switch {
		case c == '\\':
			b.WriteString(`\\`)
		case c == '"':
			b.WriteString(`\"`)
		case c == '\n':
			b.WriteString(`\n`)
		case c == '\r':
			b.WriteString(`\r`)
		case c == '\t':
			b.WriteString(`\t`)
		case c == '$' && i+1 < len(s) && s[i+1] == '{':
			b.WriteString("$${")
			i++
		case c == '%' && i+1 < len(s) && s[i+1] == '{':
			b.WriteString("%%{")
			i++
		default:
			b.WriteByte(c)
		}
	}
	b.WriteByte('"')
	return b.String()
}

const tfEncryptionStrictTail = `state {
  method   = method.aes_gcm.oci_state
  enforced = true
}
plan {
  method   = method.aes_gcm.oci_state
  enforced = true
}
`

const tfEncryptionMigrateTail = `method "unencrypted" "migrate" {}
state {
  method = method.aes_gcm.oci_state
  fallback {
    method = method.unencrypted.migrate
  }
}
plan {
  method = method.aes_gcm.oci_state
  fallback {
    method = method.unencrypted.migrate
  }
}
`

func buildTFEncryption(passphrase string, migrateUnencrypted bool) string {
	var b strings.Builder
	b.WriteString("key_provider \"pbkdf2\" \"oci_passphrase\" {\n")
	b.WriteString("  passphrase    = ")
	b.WriteString(hclQuote(passphrase))
	b.WriteString("\n")
	b.WriteString(`  key_length    = 32
  iterations    = 600000
  hash_function = "sha512"
}
method "aes_gcm" "oci_state" {
  keys = key_provider.pbkdf2.oci_passphrase
}
`)
	if migrateUnencrypted {
		b.WriteString(tfEncryptionMigrateTail)
	} else {
		b.WriteString(tfEncryptionStrictTail)
	}
	return b.String()
}

func injectInitBackendConfig(args []string, subcmdIdx int, cfg backendConfig) []string {
	afterInit := args[subcmdIdx+1:]
	var hasBucket, hasRegion bool
	for i := 0; i < len(afterInit); i++ {
		arg := afterInit[i]
		if arg == "-backend=false" || arg == "--backend=false" {
			return args
		}
		var cfgVal string
		switch {
		case strings.HasPrefix(arg, "-backend-config="):
			cfgVal = strings.TrimPrefix(arg, "-backend-config=")
		case strings.HasPrefix(arg, "--backend-config="):
			cfgVal = strings.TrimPrefix(arg, "--backend-config=")
		case (arg == "-backend-config" || arg == "--backend-config") && i+1 < len(afterInit):
			cfgVal = afterInit[i+1]
			i++
		}
		if strings.HasPrefix(cfgVal, "bucket=") {
			hasBucket = true
		}
		if strings.HasPrefix(cfgVal, "region=") {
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

func buildTofuEnv(baseEnv []string, cfg backendConfig, migrateUnencrypted bool) []string {
	updates := map[string]string{
		"AWS_ACCESS_KEY_ID":                cfg.AccessKeyID,
		"AWS_SECRET_ACCESS_KEY":            cfg.SecretAccessKey,
		"AWS_REGION":                       cfg.Region,
		"AWS_ENDPOINT_URL_S3":              cfg.s3Endpoint(),
		"AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
		"AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
		"TF_ENCRYPTION":                    buildTFEncryption(cfg.EncryptionPassphrase, migrateUnencrypted),
	}

	if !hasNonEmptyEnv(baseEnv, "INCUS_CONF") {
		if incusDir := findIncusConfigDir(); incusDir != "" {
			updates["INCUS_CONF"] = incusDir
		}
	}
	return proc.MergeEnv(baseEnv, updates)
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
		return proc.Run(ctx, env.Stdin, env.Stdout, env.Stderr, os.Environ(), append([]string{"tofu"}, parsed.tofuArgs...))
	}

	cfg, err := loadBackendConfig(ctx, env)
	if err != nil {
		return err
	}
	childEnv := buildTofuEnv(os.Environ(), cfg, parsed.migrateUnencrypted)
	finalArgs := parsed.tofuArgs
	if subcmd == "init" && subcmdIdx >= 0 {
		finalArgs = injectInitBackendConfig(parsed.tofuArgs, subcmdIdx, cfg)
	}
	return proc.Run(ctx, env.Stdin, env.Stdout, env.Stderr, childEnv, append([]string{"tofu"}, finalArgs...))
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
	encVer, _ := doc["encryption_version"].(string)
	meta, _ := doc["meta"].(map[string]any)
	_, hasPBKDF2 := meta["key_provider.pbkdf2.oci_passphrase"]
	if encData == "" || encVer == "" || !hasPBKDF2 {
		return fmt.Errorf("%s: missing OpenTofu PBKDF2/AES-GCM encryption envelope", objectKey)
	}

	fmt.Fprintf(stdout, "OK %s: %d bytes, encryption_version=%s\n", objectKey, len(body), encVer)
	return nil
}
