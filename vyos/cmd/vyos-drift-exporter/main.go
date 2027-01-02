// Command vyos-drift-exporter polls VyOS HA routers over restricted read-only
// SSH, diffs live base configuration against Forgejo main, verifies HA parity,
// and exposes Prometheus metrics.
package main

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/jackie/homelab/vyos/internal/exporter"
)

func envOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func requireEnv(key string) (string, error) {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return "", fmt.Errorf("required environment variable %s is not set", key)
	}
	return v, nil
}

func parseTargets(raw string) ([]exporter.Target, error) {
	var targets []exporter.Target
	for _, entry := range strings.Split(raw, ",") {
		entry = strings.TrimSpace(entry)
		if entry == "" {
			continue
		}
		name, addr, ok := strings.Cut(entry, "=")
		if !ok || strings.TrimSpace(name) == "" || strings.TrimSpace(addr) == "" {
			return nil, fmt.Errorf("invalid VYOS_TARGETS entry %q (expected name=host:port)", entry)
		}
		targets = append(targets, exporter.Target{
			Name:    strings.TrimSpace(name),
			Address: strings.TrimSpace(addr),
		})
	}
	if len(targets) == 0 {
		return nil, fmt.Errorf("VYOS_TARGETS must specify at least one target")
	}
	return targets, nil
}

func main() {
	logger := log.New(os.Stdout, "", log.LstdFlags)
	if err := run(logger); err != nil {
		logger.Fatalf("ERROR: %v", err)
	}
}

func run(logger *log.Logger) error {
	targetsRaw, err := requireEnv("VYOS_TARGETS")
	if err != nil {
		return err
	}
	targets, err := parseTargets(targetsRaw)
	if err != nil {
		return err
	}
	sshKeyPath, err := requireEnv("VYOS_SSH_KEY_PATH")
	if err != nil {
		return err
	}
	knownHostsPath, err := requireEnv("VYOS_SSH_KNOWN_HOSTS_PATH")
	if err != nil {
		return err
	}
	forgejoBase, err := requireEnv("FORGEJO_API_BASE")
	if err != nil {
		return err
	}

	pollInterval, err := time.ParseDuration(envOrDefault("POLL_INTERVAL", "15m"))
	if err != nil || pollInterval < 30*time.Second {
		return fmt.Errorf("invalid POLL_INTERVAL (must be >= 30s): %w", err)
	}
	sshTimeout, err := time.ParseDuration(envOrDefault("VYOS_SSH_TIMEOUT", "15s"))
	if err != nil || sshTimeout <= 0 {
		return fmt.Errorf("invalid VYOS_SSH_TIMEOUT: %w", err)
	}

	exp := exporter.New(exporter.Options{
		Targets:           targets,
		AdminSSHPubKeyRef: strings.TrimSpace(os.Getenv("VYOS_ADMIN_SSH_PUBKEY_PATH")),
		Loader: &exporter.ForgejoConfigLoader{
			APIBase:      forgejoBase,
			Owner:        envOrDefault("FORGEJO_OWNER", "homelab"),
			Repo:         envOrDefault("FORGEJO_REPO", "homelab"),
			Branch:       envOrDefault("FORGEJO_BRANCH", "main"),
			UsernamePath: strings.TrimSpace(os.Getenv("FORGEJO_USERNAME_PATH")),
			PasswordPath: strings.TrimSpace(os.Getenv("FORGEJO_PASSWORD_PATH")),
		},
		Fetcher: &exporter.SSHFetcher{
			User:           envOrDefault("VYOS_SSH_USER", "drift-ro"),
			PrivateKeyPath: sshKeyPath,
			KnownHostsPath: knownHostsPath,
			Timeout:        sshTimeout,
		},
		Logger: logger,
	})

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()

	logger.Printf("Starting vyos-drift-exporter for %d target(s) (poll=%s)", len(targets), pollInterval)
	exp.Poll(ctx)

	go func() {
		ticker := time.NewTicker(pollInterval)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				exp.Poll(ctx)
			}
		}
	}()

	listenAddr := envOrDefault("LISTEN_ADDR", ":9100")
	srv := &http.Server{
		Addr:              listenAddr,
		Handler:           exp.Handler(),
		ReadHeaderTimeout: 5 * time.Second,
	}

	errCh := make(chan error, 1)
	go func() {
		logger.Printf("Serving Prometheus metrics on %s", listenAddr)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			errCh <- err
		}
		close(errCh)
	}()

	select {
	case err := <-errCh:
		return err
	case <-ctx.Done():
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		return srv.Shutdown(shutdownCtx)
	}
}
