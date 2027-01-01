package sopsagekey

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"filippo.io/age"
	"filippo.io/age/armor"
	"github.com/google/go-cmp/cmp"
)

func TestAssuanEscapeRoundTrip(t *testing.T) {
	input := "100% secure\nline2\r\n"
	escaped := assuanEscape(input)
	if escaped != "100%25 secure%0Aline2%0D%0A" {
		t.Fatalf("assuanEscape() = %q", escaped)
	}
	unescaped, err := assuanUnescape(escaped)
	if err != nil {
		t.Fatalf("assuanUnescape: %v", err)
	}
	if string(unescaped) != input {
		t.Errorf("round-trip = %q, want %q", unescaped, input)
	}
}

func TestDecryptKeysFileAndDerivePublicKeys(t *testing.T) {
	hybridID, err := age.GenerateHybridIdentity()
	if err != nil {
		t.Fatalf("GenerateHybridIdentity: %v", err)
	}
	plaintext := []byte("# created: test\n" + hybridID.String() + "\n")

	passphrase := []byte("test-passphrase-123")
	recipient, err := age.NewScryptRecipient(string(passphrase))
	if err != nil {
		t.Fatalf("NewScryptRecipient: %v", err)
	}
	recipient.SetWorkFactor(10) // fast scrypt work factor for unit test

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

	keysPath := filepath.Join(t.TempDir(), "keys.txt.age")
	if err := os.WriteFile(keysPath, armored.Bytes(), 0o600); err != nil {
		t.Fatalf("WriteFile: %v", err)
	}

	got, err := decryptKeysFile(keysPath, passphrase)
	if err != nil {
		t.Fatalf("decryptKeysFile: %v", err)
	}
	if diff := cmp.Diff(plaintext, got); diff != "" {
		t.Errorf("decrypted plaintext mismatch (-want +got):\n%s", diff)
	}

	if _, err := decryptKeysFile(keysPath, []byte("wrong-passphrase")); err == nil {
		t.Errorf("expected error with wrong passphrase")
	}

	pubkeys, err := derivePublicKeys(got)
	if err != nil {
		t.Fatalf("derivePublicKeys: %v", err)
	}
	wantPub := []string{hybridID.Recipient().String()}
	if diff := cmp.Diff(wantPub, pubkeys); diff != "" {
		t.Errorf("pubkeys mismatch (-want +got):\n%s", diff)
	}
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

func TestDaemonPingGetLockAndZeroing(t *testing.T) {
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
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	go func() {
		errCh <- serveDaemon(ctx, paths, ttlConfig{Idle: 5 * time.Second, Max: 10 * time.Second}, keyBuf, ready)
	}()
	waitReady(t, ready, errCh)

	info, err := os.Stat(paths.SockPath)
	if err != nil {
		t.Fatalf("Stat(sock): %v", err)
	}
	if info.Mode().Perm() != 0o600 {
		t.Errorf("socket mode = %o, want 0600", info.Mode().Perm())
	}

	pong, ok := queryAgent(paths.SockPath, []byte("PING\n"))
	if !ok || string(pong) != "PONG\n" {
		t.Fatalf("PING = (%q, %v), want (PONG\\n, true)", pong, ok)
	}

	got, ok := queryAgent(paths.SockPath, []byte("GET\n"))
	if !ok || !bytes.Equal(got, wantResp) {
		t.Fatalf("GET = (%q, %v), want (%q, true)", got, ok, wantResp)
	}

	lockResp, ok := queryAgent(paths.SockPath, []byte("LOCK\n"))
	if !ok || string(lockResp) != "OK\n" {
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
	if _, err := os.Stat(paths.SockPath); !os.IsNotExist(err) {
		t.Errorf("expected socket %s to be removed on exit", paths.SockPath)
	}
}

func TestDaemonIdleTTLExpiry(t *testing.T) {
	dir := shortTempDir(t)
	paths := agentPaths{
		Dir:      dir,
		SockPath: filepath.Join(dir, "agent.sock"),
	}
	keyBuf := []byte("AGE-SECRET-KEY-TEST\n")

	ready := make(chan struct{})
	errCh := make(chan error, 1)
	go func() {
		errCh <- serveDaemon(context.Background(), paths, ttlConfig{Idle: 60 * time.Millisecond, Max: 5 * time.Second}, keyBuf, ready)
	}()
	waitReady(t, ready, errCh)

	select {
	case err := <-errCh:
		if err != nil {
			t.Fatalf("serveDaemon returned error: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatalf("daemon did not exit after idle TTL")
	}
}
