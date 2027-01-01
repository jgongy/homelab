// Package sopsagekey implements the "homelabctl sops-age-key" RAM-only SOPS
// post-quantum age key agent with Assuan pinentry UX and pure-Go decryption.
package sopsagekey

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/jackie/homelab/tools/internal/cli"
	"golang.org/x/sys/unix"
)

const (
	defaultIdleTTLSeconds = 3600
	defaultMaxTTLSeconds  = 14400
)

type agentPaths struct {
	Dir      string
	KeysFile string
	SockPath string
	LockPath string
}

type ttlConfig struct {
	Idle time.Duration
	Max  time.Duration
}

// Command returns the sops-age-key subcommand definition.
func Command() cli.Command {
	return cli.Command{
		Name:    "sops-age-key",
		Summary: "RAM-only SOPS post-quantum age key agent for SOPS_AGE_KEY_CMD",
		Run:     run,
	}
}

func defaultPaths() (agentPaths, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return agentPaths{}, fmt.Errorf("resolving home directory: %w", err)
	}
	dir := filepath.Join(home, ".config", "sops", "age")
	return agentPaths{
		Dir:      dir,
		KeysFile: filepath.Join(dir, "keys.txt.age"),
		SockPath: filepath.Join(dir, "agent.sock"),
		LockPath: filepath.Join(dir, "agent.lock"),
	}, nil
}

func defaultTTLs() ttlConfig {
	return ttlConfig{
		Idle: time.Duration(envInt("SOPS_AGE_AGENT_IDLE_TTL", defaultIdleTTLSeconds)) * time.Second,
		Max:  time.Duration(envInt("SOPS_AGE_AGENT_MAX_TTL", defaultMaxTTLSeconds)) * time.Second,
	}
}

func envInt(key string, fallback int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return fallback
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n <= 0 {
		return fallback
	}
	return n
}

func queryAgent(sockPath string, command []byte) ([]byte, bool) {
	conn, err := net.DialTimeout("unix", sockPath, 5*time.Second)
	if err != nil {
		return nil, false
	}
	defer conn.Close()

	_ = conn.SetDeadline(time.Now().Add(5 * time.Second))
	if _, err := conn.Write(command); err != nil {
		return nil, false
	}
	resp, err := io.ReadAll(conn)
	if err != nil {
		return nil, false
	}
	return resp, true
}

func spawnDaemon(paths agentPaths, keyBytes []byte) error {
	exe, err := os.Executable()
	if err != nil {
		return fmt.Errorf("locating homelabctl executable: %w", err)
	}
	rPipe, wPipe, err := os.Pipe()
	if err != nil {
		return fmt.Errorf("creating daemon key pipe: %w", err)
	}

	// ExtraFiles[0] is guaranteed to be file descriptor 3 in the child process.
	cmd := exec.Command(exe, "sops-age-key", "--daemon-fd", "3")
	cmd.Stdin = nil
	cmd.Stdout = nil
	cmd.Stderr = nil
	cmd.ExtraFiles = []*os.File{rPipe}
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}

	if err := cmd.Start(); err != nil {
		_ = rPipe.Close()
		_ = wPipe.Close()
		return fmt.Errorf("starting sops-age-key daemon: %w", err)
	}
	_ = rPipe.Close()

	_, writeErr := wPipe.Write(keyBytes)
	closeErr := wPipe.Close()
	if writeErr != nil {
		return fmt.Errorf("transferring key to daemon: %w", writeErr)
	}
	if closeErr != nil {
		return fmt.Errorf("closing daemon pipe: %w", closeErr)
	}

	for range 250 {
		if resp, ok := queryAgent(paths.SockPath, []byte("PING\n")); ok && bytes.Equal(resp, []byte("PONG\n")) {
			return nil
		}
		time.Sleep(20 * time.Millisecond)
	}
	return fmt.Errorf("timed out waiting for sops-age-key daemon socket")
}

func ensureUnlocked(
	ctx context.Context,
	paths agentPaths,
	promptFn func(ctx context.Context, errorMsg string) ([]byte, bool, error),
	spawnFn func(paths agentPaths, keyBytes []byte) error,
) ([]byte, error) {
	if _, err := os.Stat(paths.KeysFile); err != nil {
		return nil, fmt.Errorf("missing encrypted age identity file: %s", paths.KeysFile)
	}

	if resp, ok := queryAgent(paths.SockPath, []byte("GET\n")); ok && bytes.HasPrefix(resp, []byte("OK\n")) {
		return resp[3:], nil
	}

	if err := os.MkdirAll(paths.Dir, 0o700); err != nil {
		return nil, fmt.Errorf("creating %s: %w", paths.Dir, err)
	}
	if err := os.Chmod(paths.Dir, 0o700); err != nil {
		return nil, fmt.Errorf("securing %s: %w", paths.Dir, err)
	}

	lockFile, err := os.OpenFile(paths.LockPath, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, fmt.Errorf("opening lock file %s: %w", paths.LockPath, err)
	}
	defer lockFile.Close()

	if err := unix.Flock(int(lockFile.Fd()), unix.LOCK_EX); err != nil {
		return nil, fmt.Errorf("locking %s: %w", paths.LockPath, err)
	}
	defer func() {
		_ = unix.Flock(int(lockFile.Fd()), unix.LOCK_UN)
	}()

	if resp, ok := queryAgent(paths.SockPath, []byte("GET\n")); ok && bytes.HasPrefix(resp, []byte("OK\n")) {
		return resp[3:], nil
	}

	var errorMsg string
	for range 3 {
		passphrase, cancelled, err := promptFn(ctx, errorMsg)
		if err != nil {
			clear(passphrase)
			return nil, err
		}
		if cancelled {
			clear(passphrase)
			return nil, &cli.ExitError{Code: 1}
		}

		plaintext, decErr := decryptKeysFile(paths.KeysFile, passphrase)
		clear(passphrase)
		if decErr == nil {
			if err := spawnFn(paths, plaintext); err != nil {
				clear(plaintext)
				return nil, err
			}
			return plaintext, nil
		}
		errorMsg = "Failed to decrypt age key file, please try again."
	}
	return nil, &cli.ExitError{Code: 1}
}

func runDaemonFromFD(paths agentPaths, ttls ttlConfig, pipeFD int) error {
	pipeFile := os.NewFile(uintptr(pipeFD), "key-pipe")
	if pipeFile == nil {
		return fmt.Errorf("invalid daemon pipe descriptor %d", pipeFD)
	}
	keyBuf, err := io.ReadAll(pipeFile)
	_ = pipeFile.Close()
	if err != nil {
		clear(keyBuf)
		return fmt.Errorf("reading key from daemon pipe: %w", err)
	}
	if len(keyBuf) == 0 {
		return &cli.ExitError{Code: 1}
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	return serveDaemon(ctx, paths, ttls, keyBuf, nil)
}

// serveDaemon serves keyBuf over a 0600 Unix socket until LOCK, idle/max TTL
// expiry, or context cancellation, zeroing keyBuf and unlinking the socket on exit.
func serveDaemon(ctx context.Context, paths agentPaths, ttls ttlConfig, keyBuf []byte, readyCh chan<- struct{}) error {
	defer clear(keyBuf)

	if err := os.MkdirAll(paths.Dir, 0o700); err != nil {
		return fmt.Errorf("creating %s: %w", paths.Dir, err)
	}
	if err := os.Chmod(paths.Dir, 0o700); err != nil {
		return fmt.Errorf("securing %s: %w", paths.Dir, err)
	}
	_ = os.Remove(paths.SockPath)

	oldUmask := unix.Umask(0o077)
	ln, err := net.Listen("unix", paths.SockPath)
	unix.Umask(oldUmask)
	if err != nil {
		return fmt.Errorf("binding Unix socket %s: %w", paths.SockPath, err)
	}
	if err := os.Chmod(paths.SockPath, 0o600); err != nil {
		_ = ln.Close()
		_ = os.Remove(paths.SockPath)
		return fmt.Errorf("securing Unix socket %s: %w", paths.SockPath, err)
	}

	var closeOnce sync.Once
	closeListener := func() {
		closeOnce.Do(func() {
			_ = ln.Close()
		})
	}
	defer func() {
		closeListener()
		_ = os.Remove(paths.SockPath)
	}()

	touchCh := make(chan struct{}, 1)
	stopCh := make(chan struct{}, 1)
	doneCh := make(chan struct{})
	defer close(doneCh)

	go func() {
		idleTimer := time.NewTimer(ttls.Idle)
		defer idleTimer.Stop()
		maxTimer := time.NewTimer(ttls.Max)
		defer maxTimer.Stop()

		for {
			select {
			case <-doneCh:
				return
			case <-ctx.Done():
				closeListener()
				return
			case <-stopCh:
				closeListener()
				return
			case <-maxTimer.C:
				closeListener()
				return
			case <-idleTimer.C:
				closeListener()
				return
			case <-touchCh:
				if !idleTimer.Stop() {
					select {
					case <-idleTimer.C:
					default:
					}
				}
				idleTimer.Reset(ttls.Idle)
			}
		}
	}()

	if readyCh != nil {
		close(readyCh)
	}

	for {
		conn, err := ln.Accept()
		if err != nil {
			if errors.Is(err, net.ErrClosed) {
				return nil
			}
			return nil
		}
		locked := handleClient(conn, keyBuf, touchCh)
		if locked {
			select {
			case stopCh <- struct{}{}:
			default:
			}
			closeListener()
			return nil
		}
	}
}

func handleClient(conn net.Conn, keyBuf []byte, touchCh chan<- struct{}) bool {
	defer conn.Close()
	_ = conn.SetDeadline(time.Now().Add(2 * time.Second))

	reader := bufio.NewReaderSize(conn, 128)
	line, err := reader.ReadString('\n')
	if err != nil && !errors.Is(err, io.EOF) {
		return false
	}
	switch strings.TrimSpace(line) {
	case "PING":
		_, _ = conn.Write([]byte("PONG\n"))
	case "GET":
		select {
		case touchCh <- struct{}{}:
		default:
		}
		_, _ = conn.Write([]byte("OK\n"))
		_, _ = conn.Write(keyBuf)
	case "LOCK":
		_, _ = conn.Write([]byte("OK\n"))
		return true
	default:
		_, _ = conn.Write([]byte("ERR unknown command\n"))
	}
	return false
}

func run(ctx context.Context, env cli.Env, args []string) error {
	fs := flag.NewFlagSet("sops-age-key", flag.ContinueOnError)
	fs.SetOutput(env.Stderr)

	unlock := fs.Bool("unlock", false, "Unlock key into RAM daemon without printing it")
	lock := fs.Bool("lock", false, "Lock and clear RAM daemon")
	status := fs.Bool("status", false, "Print agent lock status")
	pubkey := fs.Bool("pubkey", false, "Print the public age recipient")
	daemonFD := fs.Int("daemon-fd", -1, "")
	fs.Usage = func() {
		fmt.Fprintln(env.Stderr, "Usage: homelabctl sops-age-key [--unlock|--lock|--status|--pubkey]")
		fmt.Fprintln(env.Stderr)
		fmt.Fprintln(env.Stderr, "Flags:")
		fmt.Fprintln(env.Stderr, "  --unlock   Unlock key into RAM daemon without printing it")
		fmt.Fprintln(env.Stderr, "  --lock     Lock and clear RAM daemon")
		fmt.Fprintln(env.Stderr, "  --status   Print agent lock status")
		fmt.Fprintln(env.Stderr, "  --pubkey   Print the public age recipient")
	}

	if err := fs.Parse(args); err != nil {
		return err
	}
	if fs.NArg() > 0 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("unexpected positional arguments: %v", fs.Args())}
	}

	modeCount := boolInt(*unlock) + boolInt(*lock) + boolInt(*status) + boolInt(*pubkey) + boolInt(*daemonFD >= 0)
	if modeCount > 1 {
		return &cli.ExitError{Code: 2, Err: fmt.Errorf("--unlock, --lock, --status, and --pubkey are mutually exclusive")}
	}

	paths, err := defaultPaths()
	if err != nil {
		return err
	}

	if *daemonFD >= 0 {
		return runDaemonFromFD(paths, defaultTTLs(), *daemonFD)
	}
	if *lock {
		_, _ = queryAgent(paths.SockPath, []byte("LOCK\n"))
		return nil
	}
	if *status {
		if resp, ok := queryAgent(paths.SockPath, []byte("PING\n")); ok && bytes.Equal(resp, []byte("PONG\n")) {
			fmt.Fprintln(env.Stdout, "unlocked")
		} else {
			fmt.Fprintln(env.Stdout, "locked")
		}
		return nil
	}

	var keyBytes []byte
	if envKey := os.Getenv("SOPS_AGE_KEY"); envKey != "" {
		keyBytes = []byte(envKey)
	} else {
		keyBytes, err = ensureUnlocked(ctx, paths, func(ctx context.Context, errMsg string) ([]byte, bool, error) {
			return promptPinentry(ctx, "", errMsg)
		}, spawnDaemon)
		if err != nil {
			return err
		}
	}
	defer clear(keyBytes)

	if *unlock {
		return nil
	}
	if *pubkey {
		pubkeys, err := derivePublicKeys(keyBytes)
		if err != nil {
			return err
		}
		for _, pk := range pubkeys {
			fmt.Fprintln(env.Stdout, pk)
		}
		return nil
	}

	_, err = env.Stdout.Write(keyBytes)
	return err
}

func boolInt(b bool) int {
	if b {
		return 1
	}
	return 0
}
