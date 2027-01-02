package exporter

import (
	"context"
	"fmt"
	"log"
	"net/http"
	"os"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/diff"
	"github.com/jackie/homelab/vyos/internal/render"
)

const maxLoggedDiffLines = 40

// Options configures an Exporter instance.
type Options struct {
	Targets           []Target
	AdminSSHPubKey    string // optional raw "<type> <key>" text; uses DummySSHPubKey when empty
	AdminSSHPubKeyRef string // optional path to file containing non-secret admin SSH public key
	Loader            ConfigLoader
	Fetcher           SnapshotFetcher
	Logger            *log.Logger
	Now               func() time.Time
}

type hostState struct {
	Reachable          bool
	DriftKnown         bool
	DriftDetected      bool
	DiffLines          int
	VRRPMaster         bool
	VRRPSentinelBad    bool
	SnapshotEpoch      int64
	Services           map[string]bool
	RunningConfigLines []string
}

type pollState struct {
	Initialized     bool
	GitFetchOK      bool
	GitRevision     string
	LastSuccessUnix int64
	HAParityKnown   bool
	HAConfigInSync  bool
	Hosts           map[string]hostState
}

// Exporter polls VyOS targets and serves Prometheus metrics.
type Exporter struct {
	opts Options

	mu    sync.RWMutex
	state pollState
}

// New creates a VyOS drift exporter.
func New(opts Options) *Exporter {
	if opts.Logger == nil {
		opts.Logger = log.New(os.Stdout, "", log.LstdFlags)
	}
	if opts.Now == nil {
		opts.Now = time.Now
	}
	return &Exporter{
		opts: opts,
		state: pollState{
			Hosts: make(map[string]hostState, len(opts.Targets)),
		},
	}
}

func (e *Exporter) resolveAdminPubKey() (config.HostOptions, error) {
	if strings.TrimSpace(e.opts.AdminSSHPubKey) != "" {
		return config.HostOptions{SSHPubKeyText: e.opts.AdminSSHPubKey}, nil
	}
	if e.opts.AdminSSHPubKeyRef != "" {
		raw, err := os.ReadFile(e.opts.AdminSSHPubKeyRef)
		if err != nil {
			return config.HostOptions{}, fmt.Errorf("reading admin SSH public key %s: %w", e.opts.AdminSSHPubKeyRef, err)
		}
		return config.HostOptions{SSHPubKeyText: string(raw)}, nil
	}
	return config.HostOptions{DummySSHPubKey: true}, nil
}

// Poll executes one full drift and HA check across all configured VyOS targets.
func (e *Exporter) Poll(ctx context.Context) {
	next := pollState{
		Initialized: true,
		Hosts:       make(map[string]hostState, len(e.opts.Targets)),
	}

	e.mu.RLock()
	next.LastSuccessUnix = e.state.LastSuccessUnix
	e.mu.RUnlock()

	cfg, sha, err := e.opts.Loader.Load(ctx)
	if err != nil {
		e.opts.Logger.Printf("ERROR: failed loading desired VyOS config from Git: %v", err)
	} else {
		next.GitFetchOK = true
		next.GitRevision = sha
	}

	hostOpts, keyErr := e.resolveAdminPubKey()
	if keyErr != nil {
		e.opts.Logger.Printf("ERROR: %v", keyErr)
		next.GitFetchOK = false
		cfg = nil
	}

	hostContexts := make(map[string]config.HostContext, len(e.opts.Targets))
	allReachable := len(e.opts.Targets) > 0

	for _, target := range e.opts.Targets {
		hs := hostState{Services: make(map[string]bool, len(ServiceNames))}
		snap, fetchErr := e.opts.Fetcher.Fetch(ctx, target)
		if fetchErr != nil {
			allReachable = false
			e.opts.Logger.Printf("ERROR: failed fetching VyOS snapshot from %s (%s): %v", target.Name, target.Address, fetchErr)
			next.Hosts[target.Name] = hs
			continue
		}

		hs.Reachable = true
		hs.VRRPMaster = snap.VRRPMaster
		hs.VRRPSentinelBad = snap.VRRPMaster != snap.VRRPSentinel
		hs.SnapshotEpoch = snap.SnapshotEpoch
		hs.Services = snap.Services
		hs.RunningConfigLines = snap.ConfigLines

		if cfg != nil {
			hctx, ctxErr := config.BuildHostContext(cfg, target.Name, hostOpts)
			if ctxErr != nil {
				e.opts.Logger.Printf("ERROR: building host context for %s: %v", target.Name, ctxErr)
			} else {
				hostContexts[target.Name] = hctx
				desired, renderErr := render.Section(cfg, hctx, "base")
				if renderErr != nil {
					e.opts.Logger.Printf("ERROR: rendering desired config for %s: %v", target.Name, renderErr)
				} else {
					diffLines, diffErr := diff.Compute(snap.ConfigLines, desired, "base")
					if diffErr != nil {
						e.opts.Logger.Printf("ERROR: computing diff for %s: %v", target.Name, diffErr)
					} else {
						hs.DriftKnown = true
						hs.DiffLines = len(diffLines)
						hs.DriftDetected = len(diffLines) > 0
						if hs.DriftDetected {
							e.logDrift(target.Name, sha, diffLines)
						}
					}
				}
			}
		}
		next.Hosts[target.Name] = hs
	}

	if len(e.opts.Targets) == 2 {
		t0, t1 := e.opts.Targets[0].Name, e.opts.Targets[1].Name
		h0, h1 := next.Hosts[t0], next.Hosts[t1]
		ctx0, ok0 := hostContexts[t0]
		ctx1, ok1 := hostContexts[t1]
		if h0.Reachable && h1.Reachable && ok0 && ok1 {
			inSync, parityErr := HAConfigsInSync(ctx0, ctx1, h0.RunningConfigLines, h1.RunningConfigLines)
			if parityErr != nil {
				e.opts.Logger.Printf("ERROR: computing HA parity between %s and %s: %v", t0, t1, parityErr)
			} else {
				next.HAParityKnown = true
				next.HAConfigInSync = inSync
				if !inSync {
					e.opts.Logger.Printf("WARN: VyOS HA config mismatch detected between %s and %s", t0, t1)
				}
			}
		}
	}

	if next.GitFetchOK && allReachable {
		next.LastSuccessUnix = e.opts.Now().Unix()
	}

	e.mu.Lock()
	e.state = next
	e.mu.Unlock()
}

func (e *Exporter) logDrift(hostName, sha string, diffLines []string) {
	shortSHA := sha
	if len(shortSHA) > 12 {
		shortSHA = shortSHA[:12]
	}
	shown := diffLines
	truncated := 0
	if len(shown) > maxLoggedDiffLines {
		truncated = len(shown) - maxLoggedDiffLines
		shown = shown[:maxLoggedDiffLines]
	}
	var b strings.Builder
	fmt.Fprintf(&b, "WARN: VyOS config drift detected on %s vs git %s (%d diff lines):", hostName, shortSHA, len(diffLines))
	for _, line := range shown {
		b.WriteString("\n  ")
		b.WriteString(line)
	}
	if truncated > 0 {
		fmt.Fprintf(&b, "\n  ... (%d additional lines omitted)", truncated)
	}
	e.opts.Logger.Print(b.String())
}

// Handler returns an HTTP handler serving /metrics and /healthz.
func (e *Exporter) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok\n"))
	})
	mux.HandleFunc("/metrics", e.serveMetrics)
	return mux
}

func boolFloat(v bool) int {
	if v {
		return 1
	}
	return 0
}

func (e *Exporter) serveMetrics(w http.ResponseWriter, _ *http.Request) {
	e.mu.RLock()
	st := e.state
	e.mu.RUnlock()

	hostNames := make([]string, 0, len(e.opts.Targets))
	for _, t := range e.opts.Targets {
		hostNames = append(hostNames, t.Name)
	}
	slices.Sort(hostNames)

	var b strings.Builder
	writeMetricHeader := func(name, help, typ string) {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s %s\n", name, help, name, typ)
	}

	writeMetricHeader("vyos_drift_git_fetch_ok", "1 if the latest Forgejo config fetch succeeded, 0 otherwise.", "gauge")
	fmt.Fprintf(&b, "vyos_drift_git_fetch_ok %d\n", boolFloat(st.GitFetchOK))

	writeMetricHeader("vyos_drift_check_last_success_timestamp_seconds", "Unix timestamp of the last full successful VyOS drift poll.", "gauge")
	fmt.Fprintf(&b, "vyos_drift_check_last_success_timestamp_seconds %d\n", st.LastSuccessUnix)

	writeMetricHeader("vyos_target_reachable", "1 if the VyOS target returned a valid snapshot over SSH, 0 otherwise.", "gauge")
	for _, name := range hostNames {
		fmt.Fprintf(&b, "vyos_target_reachable{host=%q} %d\n", name, boolFloat(st.Hosts[name].Reachable))
	}

	writeMetricHeader("vyos_config_drift_detected", "1 if live base config differs from Git main, 0 if clean.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if hs.DriftKnown {
			fmt.Fprintf(&b, "vyos_config_drift_detected{host=%q} %d\n", name, boolFloat(hs.DriftDetected))
		}
	}

	writeMetricHeader("vyos_config_drift_diff_lines", "Number of ordered delete/set commands required to reconcile live base config with Git main.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if hs.DriftKnown {
			fmt.Fprintf(&b, "vyos_config_drift_diff_lines{host=%q} %d\n", name, hs.DiffLines)
		}
	}

	writeMetricHeader("vyos_vrrp_master", "1 if the router currently holds the management VRRP VIP (10.0.0.1), 0 if backup.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if hs.Reachable {
			fmt.Fprintf(&b, "vyos_vrrp_master{host=%q} %d\n", name, boolFloat(hs.VRRPMaster))
		}
	}

	writeMetricHeader("vyos_vrrp_sentinel_mismatch", "1 if /run/vrrp-ha-master disagrees with the live VRRP VIP state.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if hs.Reachable {
			fmt.Fprintf(&b, "vyos_vrrp_sentinel_mismatch{host=%q} %d\n", name, boolFloat(hs.VRRPSentinelBad))
		}
	}

	writeMetricHeader("vyos_snapshot_timestamp_seconds", "Unix timestamp when the router last refreshed its on-node sanitized base snapshot.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if hs.Reachable {
			fmt.Fprintf(&b, "vyos_snapshot_timestamp_seconds{host=%q} %d\n", name, hs.SnapshotEpoch)
		}
	}

	writeMetricHeader("vyos_service_up", "1 if the critical VyOS systemd service is active, 0 otherwise.", "gauge")
	for _, name := range hostNames {
		hs := st.Hosts[name]
		if !hs.Reachable {
			continue
		}
		for _, svc := range ServiceNames {
			fmt.Fprintf(&b, "vyos_service_up{host=%q,service=%q} %d\n", name, svc, boolFloat(hs.Services[svc]))
		}
	}

	writeMetricHeader("vyos_ha_config_in_sync", "1 if vyos-00 and vyos-01 match on all shared normalized base configuration, 0 if diverged.", "gauge")
	if st.HAParityKnown {
		fmt.Fprintf(&b, "vyos_ha_config_in_sync %d\n", boolFloat(st.HAConfigInSync))
	}

	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	_, _ = w.Write([]byte(b.String()))
}
