// Package exporter polls VyOS routers over restricted read-only SSH, diffs
// running base configuration against Git, checks HA peer parity, and exposes
// Prometheus metrics.
package exporter

import (
	"bytes"
	"context"
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"
	"golang.org/x/crypto/ssh/knownhosts"
)

const baseConfigDelimiter = "---BASE-CONFIG---"

// ServiceNames lists the systemd services reported in snapshots in deterministic order.
var ServiceNames = []string{"keepalived", "kea", "conntrackd", "frr", "incus_agent"}

// Snapshot holds the parsed output of vyos-drift-snapshot.sh dump.
type Snapshot struct {
	Hostname      string
	SnapshotEpoch int64
	VRRPMaster    bool
	VRRPSentinel  bool
	Services      map[string]bool
	ConfigLines   []string
}

// Target identifies a VyOS router endpoint to poll.
type Target struct {
	Name    string
	Address string // host:port, e.g. "[fd0d:5283:9200:1000::2]:22"
}

// SnapshotFetcher retrieves a Snapshot from a VyOS target.
type SnapshotFetcher interface {
	Fetch(ctx context.Context, target Target) (Snapshot, error)
}

// ParseSnapshot decodes the sectioned text payload emitted by vyos-drift-snapshot.sh dump.
func ParseSnapshot(raw string) (Snapshot, error) {
	header, body, found := strings.Cut(raw, baseConfigDelimiter)
	if !found {
		return Snapshot{}, fmt.Errorf("snapshot missing %q delimiter", baseConfigDelimiter)
	}

	snap := Snapshot{
		Services: make(map[string]bool, len(ServiceNames)),
	}
	for _, line := range strings.Split(header, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		key, val, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		switch key {
		case "hostname":
			snap.Hostname = val
		case "snapshot_epoch":
			n, err := strconv.ParseInt(val, 10, 64)
			if err != nil {
				return Snapshot{}, fmt.Errorf("invalid snapshot_epoch %q: %w", val, err)
			}
			snap.SnapshotEpoch = n
		case "vrrp_master":
			snap.VRRPMaster = val == "1"
		case "vrrp_sentinel":
			snap.VRRPSentinel = val == "1"
		default:
			if svc, isSvc := strings.CutPrefix(key, "svc_"); isSvc {
				snap.Services[svc] = val == "1"
			}
		}
	}
	if snap.Hostname == "" {
		return Snapshot{}, fmt.Errorf("snapshot header missing hostname")
	}

	for _, line := range strings.Split(body, "\n") {
		trimmed := strings.TrimSpace(line)
		if trimmed != "" {
			snap.ConfigLines = append(snap.ConfigLines, trimmed)
		}
	}
	return snap, nil
}

// SSHFetcher connects to VyOS targets as a restricted operator user with pinned host keys.
type SSHFetcher struct {
	User           string
	PrivateKeyPath string
	KnownHostsPath string
	Timeout        time.Duration
}

// Fetch dials target over SSH, invokes the server-enforced forced command, and parses the snapshot.
func (f *SSHFetcher) Fetch(ctx context.Context, target Target) (Snapshot, error) {
	keyBytes, err := os.ReadFile(f.PrivateKeyPath)
	if err != nil {
		return Snapshot{}, fmt.Errorf("reading SSH private key: %w", err)
	}
	signer, err := ssh.ParsePrivateKey(keyBytes)
	if err != nil {
		return Snapshot{}, fmt.Errorf("parsing SSH private key: %w", err)
	}
	hostKeyCallback, err := knownhosts.New(f.KnownHostsPath)
	if err != nil {
		return Snapshot{}, fmt.Errorf("loading SSH known_hosts: %w", err)
	}

	timeout := f.Timeout
	if timeout <= 0 {
		timeout = 15 * time.Second
	}
	dialCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	var dialer net.Dialer
	rawConn, err := dialer.DialContext(dialCtx, "tcp", target.Address)
	if err != nil {
		return Snapshot{}, fmt.Errorf("dialing %s (%s): %w", target.Name, target.Address, err)
	}
	_ = rawConn.SetDeadline(time.Now().Add(timeout))

	sshCfg := &ssh.ClientConfig{
		User:            f.User,
		Auth:            []ssh.AuthMethod{ssh.PublicKeys(signer)},
		HostKeyCallback: hostKeyCallback,
		Timeout:         timeout,
	}
	conn, chans, reqs, err := ssh.NewClientConn(rawConn, target.Address, sshCfg)
	if err != nil {
		_ = rawConn.Close()
		return Snapshot{}, fmt.Errorf("SSH handshake with %s (%s): %w", target.Name, target.Address, err)
	}
	client := ssh.NewClient(conn, chans, reqs)
	defer func() { _ = client.Close() }()

	sess, err := client.NewSession()
	if err != nil {
		return Snapshot{}, fmt.Errorf("creating SSH session on %s: %w", target.Name, err)
	}
	defer func() { _ = sess.Close() }()

	var stdout, stderr bytes.Buffer
	sess.Stdout = &stdout
	sess.Stderr = &stderr
	// Server-side authorized_keys ForceCommand ignores client arguments and executes dump.
	if err := sess.Run("dump"); err != nil {
		return Snapshot{}, fmt.Errorf("running snapshot command on %s: %w (stderr: %s)", target.Name, err, strings.TrimSpace(stderr.String()))
	}
	return ParseSnapshot(stdout.String())
}
