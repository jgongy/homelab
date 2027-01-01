package tofu

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
)

func TestFindSubcommandAndOfflineDetection(t *testing.T) {
	tests := []struct {
		name        string
		args        []string
		wantSubcmd  string
		wantOffline bool
	}{
		{name: "empty args", args: nil, wantSubcmd: "", wantOffline: true},
		{name: "chdir equals fmt", args: []string{"-chdir=opentofu", "fmt", "-check"}, wantSubcmd: "fmt", wantOffline: true},
		{name: "chdir space validate", args: []string{"-chdir", "opentofu", "validate"}, wantSubcmd: "validate", wantOffline: true},
		{name: "providers lock", args: []string{"-chdir=opentofu", "providers", "lock"}, wantSubcmd: "providers", wantOffline: true},
		{name: "providers schema", args: []string{"providers", "schema"}, wantSubcmd: "providers", wantOffline: false},
		{name: "plan online", args: []string{"-chdir=opentofu", "plan", "-detailed-exitcode"}, wantSubcmd: "plan", wantOffline: false},
		{name: "init online", args: []string{"-chdir=opentofu", "init"}, wantSubcmd: "init", wantOffline: false},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			subcmd, idx := findSubcommand(tc.args)
			if subcmd != tc.wantSubcmd {
				t.Errorf("findSubcommand(%v) = %q, want %q", tc.args, subcmd, tc.wantSubcmd)
			}
			if got := isOfflineCommand(tc.args, subcmd, idx); got != tc.wantOffline {
				t.Errorf("isOfflineCommand(%v) = %v, want %v", tc.args, got, tc.wantOffline)
			}
		})
	}
}

func TestInjectInitBackendConfig(t *testing.T) {
	cfg := backendConfig{Bucket: "tf-state", Region: "us-ashburn-1"}

	tests := []struct {
		name string
		args []string
		want []string
	}{
		{
			name: "injects both bucket and region",
			args: []string{"-chdir=opentofu", "init", "-upgrade"},
			want: []string{"-chdir=opentofu", "init", "-backend-config=bucket=tf-state", "-backend-config=region=us-ashburn-1", "-upgrade"},
		},
		{
			name: "skips when backend disabled",
			args: []string{"-chdir=opentofu", "init", "-backend=false"},
			want: []string{"-chdir=opentofu", "init", "-backend=false"},
		},
		{
			name: "preserves caller bucket override",
			args: []string{"init", "-backend-config=bucket=custom"},
			want: []string{"init", "-backend-config=region=us-ashburn-1", "-backend-config=bucket=custom"},
		},
	}

	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			_, idx := findSubcommand(tc.args)
			got := injectInitBackendConfig(tc.args, idx, cfg)
			if diff := cmp.Diff(tc.want, got); diff != "" {
				t.Errorf("injectInitBackendConfig mismatch (-want +got):\n%s", diff)
			}
		})
	}
}

func TestBuildTFEncryption(t *testing.T) {
	strict, err := buildTFEncryption(`p@ss"word`, false)
	if err != nil {
		t.Fatalf("buildTFEncryption(strict): %v", err)
	}
	if !strings.Contains(strict, `passphrase    = "p@ss\"word"`) {
		t.Errorf("missing JSON-escaped passphrase in:\n%s", strict)
	}
	if !strings.Contains(strict, "enforced = true") {
		t.Errorf("expected enforced = true in strict mode")
	}

	migrate, err := buildTFEncryption("pw", true)
	if err != nil {
		t.Fatalf("buildTFEncryption(migrate): %v", err)
	}
	if !strings.Contains(migrate, `method "unencrypted" "migrate" {}`) || strings.Contains(migrate, "enforced = true") {
		t.Errorf("unexpected migrate HCL:\n%s", migrate)
	}
}

func TestVerifyRemoteEncrypted(t *testing.T) {
	cfg := backendConfig{
		Namespace:       "ns",
		Region:          "us-ashburn-1",
		Bucket:          "homelab-state",
		AccessKeyID:     "AKIAEXAMPLE",
		SecretAccessKey: "SECRETKEYEXAMPLE",
	}
	now := time.Date(2027, 1, 1, 12, 0, 0, 0, time.UTC)

	t.Run("accepts encrypted envelope and signs request", func(t *testing.T) {
		var gotAuth, gotDate, gotPath string
		srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			gotAuth = r.Header.Get("Authorization")
			gotDate = r.Header.Get("x-amz-date")
			gotPath = r.URL.Path
			_ = json.NewEncoder(w).Encode(map[string]any{
				"encryption_version": "v0",
				"encrypted_data":     "ciphertext",
				"meta": map[string]any{
					"key_provider.pbkdf2.oci_passphrase": map[string]any{},
				},
			})
		}))
		defer srv.Close()

		var stdout bytes.Buffer
		err := verifyRemoteEncrypted(context.Background(), srv.Client(), srv.URL, cfg.s3Host(), cfg, "oci/kube-oci.tfstate", now, &stdout)
		if err != nil {
			t.Fatalf("verifyRemoteEncrypted: %v", err)
		}
		if gotPath != "/homelab-state/oci/kube-oci.tfstate" {
			t.Errorf("path = %q, want /homelab-state/oci/kube-oci.tfstate", gotPath)
		}
		if gotDate != "20270101T120000Z" {
			t.Errorf("x-amz-date = %q, want 20270101T120000Z", gotDate)
		}
		if !strings.HasPrefix(gotAuth, "AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/20270101/us-ashburn-1/s3/aws4_request, SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature=") {
			t.Errorf("unexpected Authorization header: %q", gotAuth)
		}
		if !strings.Contains(stdout.String(), "OK oci/kube-oci.tfstate:") {
			t.Errorf("stdout = %q, want OK summary", stdout.String())
		}
	})

	t.Run("rejects plaintext state keys", func(t *testing.T) {
		var stdout bytes.Buffer
		body := []byte(`{"version":4,"resources":[],"encrypted_data":"x","encryption_version":"v0","meta":{"key_provider.pbkdf2.oci_passphrase":{}}}`)
		err := verifyRemoteStateDocument("stack.tfstate", body, &stdout)
		if err == nil || !strings.Contains(err.Error(), "plaintext state keys") {
			t.Fatalf("err = %v, want plaintext state keys error", err)
		}
	})

	t.Run("rejects missing encryption envelope", func(t *testing.T) {
		var stdout bytes.Buffer
		err := verifyRemoteStateDocument("stack.tfstate", []byte(`{"encrypted_data":"x"}`), &stdout)
		if err == nil || !strings.Contains(err.Error(), "encryption envelope") {
			t.Fatalf("err = %v, want encryption envelope error", err)
		}
	})
}
