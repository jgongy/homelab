package sopsagekey

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"filippo.io/age"
	"filippo.io/age/armor"
	"github.com/google/go-cmp/cmp"
)

func encryptTestKeysFile(t *testing.T, dir string, plaintext, passphrase []byte) string {
	t.Helper()
	recipient, err := age.NewScryptRecipient(string(passphrase))
	if err != nil {
		t.Fatalf("NewScryptRecipient: %v", err)
	}
	recipient.SetWorkFactor(10)

	var armored bytes.Buffer
	armWriter := armor.NewWriter(&armored)
	encWriter, err := age.Encrypt(armWriter, recipient)
	if err != nil {
		t.Fatalf("age.Encrypt: %v", err)
	}
	if _, err := encWriter.Write(plaintext); err != nil {
		t.Fatalf("Write: %v", err)
	}
	if err := encWriter.Close(); err != nil {
		t.Fatalf("encWriter.Close: %v", err)
	}
	if err := armWriter.Close(); err != nil {
		t.Fatalf("armWriter.Close: %v", err)
	}

	keysPath := filepath.Join(dir, "keys.txt.age")
	if err := os.WriteFile(keysPath, armored.Bytes(), 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	return keysPath
}

func TestAssuanEscapeRoundTrip(t *testing.T) {
	input := "100% secure\nline2\r\n"
	escaped := assuanEscape(input)
	if escaped != "100%25 secure%0Aline2%0D%0A" {
		t.Fatalf("assuanEscape() = %q", escaped)
	}
	unescaped := assuanUnescape([]byte(escaped))
	if string(unescaped) != input {
		t.Errorf("round-trip = %q, want %q", unescaped, input)
	}
}

func TestPromptPinentrySuccessCancelAndError(t *testing.T) {
	binDir := t.TempDir()
	fakePinentry := filepath.Join(binDir, "pinentry-fake")
	script := `#!/bin/sh
echo "OK pleased to meet you"
while IFS= read -r line; do
  case "$line" in
    GETPIN)
      case "$FAKE_MODE" in
        ok)
          echo "D pass%25phrase"
          echo "OK"
          ;;
        cancel)
          echo "ERR 83886179 Operation cancelled"
          ;;
        fail)
          echo "ERR 83886357 Inappropriate ioctl for device"
          ;;
      esac
      ;;
    BYE)
      echo "OK"
      exit 0
      ;;
    *)
      echo "OK"
      ;;
  esac
done
`
	if err := os.WriteFile(fakePinentry, []byte(script), 0o700); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}
	t.Setenv("GPG_TTY", "/dev/ttys001")

	t.Setenv("FAKE_MODE", "ok")
	pass, cancelled, err := promptPinentry(t.Context(), fakePinentry, "")
	if err != nil || cancelled || string(pass) != "pass%phrase" {
		t.Fatalf("ok mode = (%q, %v, %v), want (pass%%phrase, false, nil)", pass, cancelled, err)
	}

	t.Setenv("FAKE_MODE", "cancel")
	_, cancelled, err = promptPinentry(t.Context(), fakePinentry, "")
	if err != nil || !cancelled {
		t.Fatalf("cancel mode = (cancelled=%v, err=%v), want (true, nil)", cancelled, err)
	}

	t.Setenv("FAKE_MODE", "fail")
	_, cancelled, err = promptPinentry(t.Context(), fakePinentry, "")
	if err == nil || cancelled || !strings.Contains(err.Error(), "Inappropriate ioctl") {
		t.Fatalf("fail mode = (cancelled=%v, err=%v), want operational error", cancelled, err)
	}
}

func TestDecryptKeysFileAndDerivePublicKeys(t *testing.T) {
	hybridID, err := age.GenerateHybridIdentity()
	if err != nil {
		t.Fatalf("GenerateHybridIdentity: %v", err)
	}
	x25519ID, err := age.GenerateX25519Identity()
	if err != nil {
		t.Fatalf("GenerateX25519Identity: %v", err)
	}
	plaintext := []byte("# created: test\n" + hybridID.String() + "\n" + x25519ID.String() + "\n")
	passphrase := []byte("test-passphrase-123")
	keysPath := encryptTestKeysFile(t, t.TempDir(), plaintext, passphrase)

	got, err := decryptKeysFile(keysPath, passphrase)
	if err != nil {
		t.Fatalf("decryptKeysFile: %v", err)
	}
	if diff := cmp.Diff(plaintext, got); diff != "" {
		t.Errorf("decrypted plaintext mismatch (-want +got):\n%s", diff)
	}

	if _, err := decryptKeysFile(keysPath, []byte("wrong-passphrase")); !isRetryableDecryptError(err) {
		t.Errorf("wrong passphrase err = %v, want retryable decrypt error", err)
	}

	pubkeys, err := derivePublicKeys(got)
	if err != nil {
		t.Fatalf("derivePublicKeys: %v", err)
	}
	wantPub := []string{hybridID.Recipient().String(), x25519ID.Recipient().String()}
	if diff := cmp.Diff(wantPub, pubkeys); diff != "" {
		t.Errorf("pubkeys mismatch (-want +got):\n%s", diff)
	}
}

func TestEnsureUnlockedRetriesWrongPassphraseAndFailsFastOnCorruptFile(t *testing.T) {
	hybridID, err := age.GenerateHybridIdentity()
	if err != nil {
		t.Fatalf("GenerateHybridIdentity: %v", err)
	}
	plaintext := []byte(hybridID.String() + "\n")

	t.Run("retries wrong passphrase and succeeds", func(t *testing.T) {
		dir := shortTempDir(t)
		paths := agentPaths{
			Dir:      dir,
			KeysFile: encryptTestKeysFile(t, dir, plaintext, []byte("right-pw")),
			SockPath: filepath.Join(dir, "agent.sock"),
			LockPath: filepath.Join(dir, "agent.lock"),
		}

		attempts := 0
		var spawned bool
		got, err := ensureUnlocked(t.Context(), paths, func(_ context.Context, errMsg string) ([]byte, bool, error) {
			attempts++
			if attempts == 1 {
				return []byte("wrong-pw"), false, nil
			}
			if !strings.Contains(errMsg, "Incorrect passphrase") {
				t.Errorf("expected retry error message, got %q", errMsg)
			}
			return []byte("right-pw"), false, nil
		}, func(_ context.Context, _ agentPaths, keyBytes []byte) error {
			spawned = bytes.Equal(keyBytes, plaintext)
			return nil
		})
		if err != nil {
			t.Fatalf("ensureUnlocked: %v", err)
		}
		if attempts != 2 || !spawned || !bytes.Equal(got, plaintext) {
			t.Errorf("attempts=%d spawned=%v matched=%v", attempts, spawned, bytes.Equal(got, plaintext))
		}
	})

	t.Run("fails fast on corrupt keys file without retrying", func(t *testing.T) {
		dir := shortTempDir(t)
		corrupt := filepath.Join(dir, "keys.txt.age")
		if err := os.WriteFile(corrupt, []byte("not-age-data"), 0o600); err != nil {
			t.Fatalf("WriteFile: %v", err)
		}
		paths := agentPaths{
			Dir:      dir,
			KeysFile: corrupt,
			SockPath: filepath.Join(dir, "agent.sock"),
			LockPath: filepath.Join(dir, "agent.lock"),
		}

		attempts := 0
		_, err := ensureUnlocked(t.Context(), paths, func(_ context.Context, _ string) ([]byte, bool, error) {
			attempts++
			return []byte("pw"), false, nil
		}, func(context.Context, agentPaths, []byte) error { return nil })
		if err == nil || attempts != 1 {
			t.Fatalf("corrupt file: attempts=%d err=%v, want 1 attempt and immediate error", attempts, err)
		}
	})
}

func shortTempDir(t *testing.T) string {
	t.Helper()
	dir, err := os.MkdirTemp("/tmp", "sops-age-")
	if err != nil {
		t.Fatalf("MkdirTemp: %v", err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	return dir
}

func waitReady(t *testing.T, ready <-chan struct{}, errCh <-chan error) {
	t.Helper()
	select {
	case <-ready:
	case err := <-errCh:
		t.Fatalf("serveDaemon exited before ready: %v", err)
	case <-time.After(5 * time.Second):
		t.Fatalf("timed out waiting for serveDaemon ready")
	}
}

func TestDaemonPingGetUnknownLockAndZeroing(t *testing.T) {
	dir := shortTempDir(t)
	paths := agentPaths{
		Dir:      dir,
		SockPath: filepath.Join(dir, "agent.sock"),
		LockPath: filepath.Join(dir, "agent.lock"),
	}
	keyBuf := []byte("AGE-SECRET-KEY-PQ-1TESTSECRETVALUE\n")
	wantResp := append([]byte("OK\n"), keyBuf...)

	ready := make(chan struct{})
	errCh := make(chan error, 1)
	go func() {
		errCh <- serveDaemon(t.Context(), paths, ttlConfig{Idle: 5 * time.Second, Max: 10 * time.Second}, keyBuf, ready)
	}()
	waitReady(t, ready, errCh)

	info, err := os.Stat(paths.SockPath)
	if err != nil {
		t.Fatalf("Stat(sock): %v", err)
	}
	if info.Mode().Perm() != 0o600 {
		t.Errorf("socket mode = %o, want 0600", info.Mode().Perm())
	}

	if pong, ok := queryAgent(paths.SockPath, []byte("PING\n")); !ok || string(pong) != "PONG\n" {
		t.Fatalf("PING = (%q, %v), want (PONG\\n, true)", pong, ok)
	}
	if got, ok := queryAgent(paths.SockPath, []byte("GET\n")); !ok || !bytes.Equal(got, wantResp) {
		t.Fatalf("GET = (%q, %v), want (%q, true)", got, ok, wantResp)
	}
	if bad, ok := queryAgent(paths.SockPath, []byte("BOGUS\n")); !ok || !strings.HasPrefix(string(bad), "ERR ") {
		t.Fatalf("BOGUS = (%q, %v), want ERR response", bad, ok)
	}
	if lockResp, ok := queryAgent(paths.SockPath, []byte("LOCK\n")); !ok || string(lockResp) != "OK\n" {
		t.Fatalf("LOCK = (%q, %v), want (OK\\n, true)", lockResp, ok)
	}

	if err := <-errCh; err != nil {
		t.Fatalf("serveDaemon returned error: %v", err)
	}
	for i, b := range keyBuf {
		if b != 0 {
			t.Fatalf("keyBuf[%d] = %d, expected zeroed memory", i, b)
		}
	}
	if _, err := os.Stat(paths.SockPath); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("expected socket %s to be removed on exit", paths.SockPath)
	}
}

func TestDaemonDoesNotUnlinkReplacedSocketAndHonorsTTLs(t *testing.T) {
	t.Run("max TTL expiry while GET resets idle timer", func(t *testing.T) {
		dir := shortTempDir(t)
		paths := agentPaths{Dir: dir, SockPath: filepath.Join(dir, "agent.sock")}
		ready := make(chan struct{})
		errCh := make(chan error, 1)
		go func() {
			errCh <- serveDaemon(t.Context(), paths, ttlConfig{Idle: 80 * time.Millisecond, Max: 180 * time.Millisecond}, []byte("AGE-SECRET-KEY-TEST\n"), ready)
		}()
		waitReady(t, ready, errCh)

		// Keep idle timer alive past 80ms; max TTL (180ms) must still terminate the daemon.
		time.Sleep(50 * time.Millisecond)
		if _, ok := queryAgent(paths.SockPath, []byte("GET\n")); !ok {
			t.Fatalf("expected daemon still alive after 50ms")
		}
		time.Sleep(50 * time.Millisecond)
		if _, ok := queryAgent(paths.SockPath, []byte("GET\n")); !ok {
			t.Fatalf("expected GET to reset idle TTL past 100ms")
		}

		select {
		case err := <-errCh:
			if err != nil {
				t.Fatalf("serveDaemon returned error: %v", err)
			}
		case <-time.After(2 * time.Second):
			t.Fatalf("daemon did not exit after max TTL")
		}
	})

	t.Run("does not delete newer socket inode at same path", func(t *testing.T) {
		dir := shortTempDir(t)
		paths := agentPaths{Dir: dir, SockPath: filepath.Join(dir, "agent.sock")}
		ready := make(chan struct{})
		errCh := make(chan error, 1)
		ctx, cancel := context.WithCancel(t.Context())
		go func() {
			errCh <- serveDaemon(ctx, paths, ttlConfig{Idle: 5 * time.Second, Max: 10 * time.Second}, []byte("AGE-SECRET-KEY-TEST\n"), ready)
		}()
		waitReady(t, ready, errCh)

		// Simulate a newer daemon replacing the socket file before the old one exits.
		_ = os.Remove(paths.SockPath)
		if err := os.WriteFile(paths.SockPath, []byte("newer"), 0o600); err != nil {
			t.Fatalf("WriteFile: %v", err)
		}
		cancel()
		if err := <-errCh; err != nil {
			t.Fatalf("serveDaemon returned error: %v", err)
		}
		if _, err := os.Stat(paths.SockPath); err != nil {
			t.Errorf("old daemon deleted replacement socket inode: %v", err)
		}
	})
}
