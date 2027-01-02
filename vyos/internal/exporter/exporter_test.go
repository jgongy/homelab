package exporter_test

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"errors"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackie/homelab/vyos/internal/config"
	"github.com/jackie/homelab/vyos/internal/exporter"
	"github.com/jackie/homelab/vyos/internal/render"
)

type staticConfigLoader struct {
	cfg *config.VyosConfig
	sha string
	err error
}

func (s staticConfigLoader) Load(context.Context) (*config.VyosConfig, string, error) {
	return s.cfg, s.sha, s.err
}

type mockFetcher struct {
	snapshots map[string]exporter.Snapshot
	errs      map[string]error
}

func (m mockFetcher) Fetch(_ context.Context, target exporter.Target) (exporter.Snapshot, error) {
	if err := m.errs[target.Name]; err != nil {
		return exporter.Snapshot{}, err
	}
	snap, ok := m.snapshots[target.Name]
	if !ok {
		return exporter.Snapshot{}, errors.New("unexpected target " + target.Name)
	}
	return snap, nil
}

func renderRealBase(t *testing.T, cfg *config.VyosConfig, hostName string) []string {
	t.Helper()
	hctx, err := config.BuildHostContext(cfg, hostName, config.HostOptions{DummySSHPubKey: true})
	if err != nil {
		t.Fatalf("BuildHostContext %s: %v", hostName, err)
	}
	lines, err := render.Section(cfg, hctx, "base")
	if err != nil {
		t.Fatalf("render.Section %s: %v", hostName, err)
	}
	return lines
}

func allServicesUp() map[string]bool {
	m := make(map[string]bool, len(exporter.ServiceNames))
	for _, svc := range exporter.ServiceNames {
		m[svc] = true
	}
	return m
}

func scrapeMetrics(t *testing.T, exp *exporter.Exporter) string {
	t.Helper()
	req := httptest.NewRequest(http.MethodGet, "/metrics", nil)
	rec := httptest.NewRecorder()
	exp.Handler().ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("GET /metrics returned %d", rec.Code)
	}
	return rec.Body.String()
}

func TestParseSnapshot(t *testing.T) {
	raw := strings.Join([]string{
		"hostname=vyos-00",
		"snapshot_epoch=1798880000",
		"vrrp_master=0",
		"vrrp_sentinel=0",
		"svc_keepalived=1",
		"svc_kea=1",
		"svc_conntrackd=1",
		"svc_frr=1",
		"svc_incus_agent=1",
		"---BASE-CONFIG---",
		"set system host-name 'vyos-00'",
		"set firewall ipv4 input filter default-action 'drop'",
	}, "\n")

	snap, err := exporter.ParseSnapshot(raw)
	if err != nil {
		t.Fatalf("ParseSnapshot: %v", err)
	}
	if snap.Hostname != "vyos-00" || snap.SnapshotEpoch != 1798880000 || snap.VRRPMaster || snap.VRRPSentinel {
		t.Fatalf("unexpected header fields: %+v", snap)
	}
	if !snap.Services["keepalived"] || !snap.Services["frr"] || len(snap.ConfigLines) != 2 {
		t.Fatalf("unexpected parsed body/services: %+v", snap)
	}

	if _, err := exporter.ParseSnapshot("hostname=vyos-00\n"); err == nil {
		t.Fatal("expected error when delimiter is missing")
	}
}

func TestExporterCleanSymmetricAndAsymmetricDrift(t *testing.T) {
	cfg, err := config.Load("../../config")
	if err != nil {
		t.Fatalf("config.Load: %v", err)
	}
	base00 := renderRealBase(t, cfg, "vyos-00")
	base01 := renderRealBase(t, cfg, "vyos-01")
	targets := []exporter.Target{
		{Name: "vyos-00", Address: "[fd0d:5283:9200:1000::2]:22"},
		{Name: "vyos-01", Address: "[fd0d:5283:9200:1000::3]:22"},
	}

	// 1. Clean state: both routers match Git and each other.
	exp := exporter.New(exporter.Options{
		Targets: targets,
		Loader:  staticConfigLoader{cfg: cfg, sha: "abcdef1234567890"},
		Fetcher: mockFetcher{snapshots: map[string]exporter.Snapshot{
			"vyos-00": {Hostname: "vyos-00", SnapshotEpoch: 1000, VRRPMaster: false, VRRPSentinel: false, Services: allServicesUp(), ConfigLines: base00},
			"vyos-01": {Hostname: "vyos-01", SnapshotEpoch: 1000, VRRPMaster: true, VRRPSentinel: true, Services: allServicesUp(), ConfigLines: base01},
		}},
		Logger: log.New(io.Discard, "", 0),
		Now:    func() time.Time { return time.Unix(2000, 0) },
	})
	exp.Poll(context.Background())
	body := scrapeMetrics(t, exp)
	for _, want := range []string{
		`vyos_drift_git_fetch_ok 1`,
		`vyos_drift_check_last_success_timestamp_seconds 2000`,
		`vyos_target_reachable{host="vyos-00"} 1`,
		`vyos_target_reachable{host="vyos-01"} 1`,
		`vyos_config_drift_detected{host="vyos-00"} 0`,
		`vyos_config_drift_detected{host="vyos-01"} 0`,
		`vyos_vrrp_master{host="vyos-00"} 0`,
		`vyos_vrrp_master{host="vyos-01"} 1`,
		`vyos_vrrp_sentinel_mismatch{host="vyos-00"} 0`,
		`vyos_ha_config_in_sync 1`,
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("clean metrics missing %q:\n%s", want, body)
		}
	}

	// 2. Symmetric Git drift: both routers lag behind Git identically -> drift=1, ha_in_sync=1.
	dropRule := func(lines []string) []string {
		var out []string
		for _, l := range lines {
			if !strings.Contains(l, "ipv4 forward filter rule 3000 ") {
				out = append(out, l)
			}
		}
		return out
	}
	symExp := exporter.New(exporter.Options{
		Targets: targets,
		Loader:  staticConfigLoader{cfg: cfg, sha: "abcdef1234567890"},
		Fetcher: mockFetcher{snapshots: map[string]exporter.Snapshot{
			"vyos-00": {Hostname: "vyos-00", VRRPMaster: false, VRRPSentinel: false, Services: allServicesUp(), ConfigLines: dropRule(base00)},
			"vyos-01": {Hostname: "vyos-01", VRRPMaster: true, VRRPSentinel: true, Services: allServicesUp(), ConfigLines: dropRule(base01)},
		}},
		Logger: log.New(io.Discard, "", 0),
	})
	symExp.Poll(context.Background())
	symBody := scrapeMetrics(t, symExp)
	for _, want := range []string{
		`vyos_config_drift_detected{host="vyos-00"} 1`,
		`vyos_config_drift_detected{host="vyos-01"} 1`,
		`vyos_ha_config_in_sync 1`,
	} {
		if !strings.Contains(symBody, want) {
			t.Fatalf("symmetric drift metrics missing %q:\n%s", want, symBody)
		}
	}

	// 3. Asymmetric HA drift: vyos-00 drifted while vyos-01 matches Git -> ha_in_sync=0.
	asymExp := exporter.New(exporter.Options{
		Targets: targets,
		Loader:  staticConfigLoader{cfg: cfg, sha: "abcdef1234567890"},
		Fetcher: mockFetcher{snapshots: map[string]exporter.Snapshot{
			"vyos-00": {Hostname: "vyos-00", VRRPMaster: false, VRRPSentinel: false, Services: allServicesUp(), ConfigLines: dropRule(base00)},
			"vyos-01": {Hostname: "vyos-01", VRRPMaster: true, VRRPSentinel: true, Services: allServicesUp(), ConfigLines: base01},
		}},
		Logger: log.New(io.Discard, "", 0),
	})
	asymExp.Poll(context.Background())
	asymBody := scrapeMetrics(t, asymExp)
	for _, want := range []string{
		`vyos_config_drift_detected{host="vyos-00"} 1`,
		`vyos_config_drift_detected{host="vyos-01"} 0`,
		`vyos_ha_config_in_sync 0`,
	} {
		if !strings.Contains(asymBody, want) {
			t.Fatalf("asymmetric drift metrics missing %q:\n%s", want, asymBody)
		}
	}

	// 4. Unreachable standby router: vyos-00 unreachable, vyos-01 still clean, no false ha_in_sync metric.
	unreachExp := exporter.New(exporter.Options{
		Targets: targets,
		Loader:  staticConfigLoader{cfg: cfg, sha: "abcdef1234567890"},
		Fetcher: mockFetcher{
			snapshots: map[string]exporter.Snapshot{
				"vyos-01": {Hostname: "vyos-01", VRRPMaster: true, VRRPSentinel: true, Services: allServicesUp(), ConfigLines: base01},
			},
			errs: map[string]error{"vyos-00": errors.New("connection timed out")},
		},
		Logger: log.New(io.Discard, "", 0),
	})
	unreachExp.Poll(context.Background())
	unreachBody := scrapeMetrics(t, unreachExp)
	for _, want := range []string{
		`vyos_target_reachable{host="vyos-00"} 0`,
		`vyos_target_reachable{host="vyos-01"} 1`,
		`vyos_config_drift_detected{host="vyos-01"} 0`,
	} {
		if !strings.Contains(unreachBody, want) {
			t.Fatalf("unreachable metrics missing %q:\n%s", want, unreachBody)
		}
	}
	if strings.Contains(unreachBody, "\nvyos_ha_config_in_sync 0") || strings.Contains(unreachBody, "\nvyos_ha_config_in_sync 1") {
		t.Fatalf("expected vyos_ha_config_in_sync to be omitted when a peer is unreachable:\n%s", unreachBody)
	}
}

func TestForgejoConfigLoaderArchiveAndCaching(t *testing.T) {
	var archiveBuf bytes.Buffer
	gzw := gzip.NewWriter(&archiveBuf)
	tw := tar.NewWriter(gzw)
	configRoot := "../../config"
	err := filepath.WalkDir(configRoot, func(path string, d os.DirEntry, walkErr error) error {
		if walkErr != nil || d.IsDir() {
			return walkErr
		}
		rel, err := filepath.Rel(configRoot, path)
		if err != nil {
			return err
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		hdr := &tar.Header{
			Name: "homelab/vyos/config/" + filepath.ToSlash(rel),
			Mode: 0o644,
			Size: int64(len(data)),
		}
		if err := tw.WriteHeader(hdr); err != nil {
			return err
		}
		_, err = tw.Write(data)
		return err
	})
	if err != nil {
		t.Fatalf("building test tar.gz: %v", err)
	}
	if err := tw.Close(); err != nil {
		t.Fatalf("closing tar: %v", err)
	}
	if err := gzw.Close(); err != nil {
		t.Fatalf("closing gzip: %v", err)
	}

	archiveHits := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v1/repos/homelab/homelab/branches/main":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"commit":{"id":"deadbeef0123456789"}}`))
		case "/api/v1/repos/homelab/homelab/archive/deadbeef0123456789.tar.gz":
			archiveHits++
			_, _ = w.Write(archiveBuf.Bytes())
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()

	loader := &exporter.ForgejoConfigLoader{
		APIBase: srv.URL,
		Owner:   "homelab",
		Repo:    "homelab",
		Branch:  "main",
	}
	cfg1, sha1, err := loader.Load(context.Background())
	if err != nil {
		t.Fatalf("first Load: %v", err)
	}
	if sha1 != "deadbeef0123456789" || cfg1.Nodes.Len() != 2 {
		t.Fatalf("unexpected first Load result: sha=%q nodes=%d", sha1, cfg1.Nodes.Len())
	}
	_, _, err = loader.Load(context.Background())
	if err != nil {
		t.Fatalf("second Load: %v", err)
	}
	if archiveHits != 1 {
		t.Fatalf("expected cached SHA to avoid re-downloading archive, got %d hits", archiveHits)
	}
}
