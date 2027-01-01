package tofu

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/google/go-cmp/cmp"
)

func TestParseWrapperArgs(t *testing.T) {
	got, err := parseWrapperArgs([]string{"--verify-remote-encrypted=oci/kube-oci/terraform.tfstate"})
	if err != nil || !got.hasVerifyKey || got.verifyKey != "oci/kube-oci/terraform.tfstate" {
		t.Fatalf("parseWrapperArgs(=form) = (%+v, %v)", got, err)
	}

	if _, err := parseWrapperArgs([]string{"--verify-remote-encrypted", "/"}); err == nil {
		t.Errorf("expected error for slash-only object key")
	}
	if _, err := parseWrapperArgs([]string{"--verify-remote-encrypted", "k", "extra"}); err == nil {
		t.Errorf("expected error for trailing args with --verify-remote-encrypted")
	}
}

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
			name: "skips when backend disabled (single or double dash)",
			args: []string{"-chdir=opentofu", "init", "--backend=false"},
			want: []string{"-chdir=opentofu", "init", "--backend=false"},
		},
		{
			name: "preserves caller space-separated bucket override",
			args: []string{"init", "-backend-config", "bucket=custom"},
			want: []string{"init", "-backend-config=region=us-ashburn-1", "-backend-config", "bucket=custom"},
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

func TestBuildTFEncryptionEscapesHCLTemplates(t *testing.T) {
	strict := buildTFEncryption(`p@ss"word\${var.x}%{if true}`, false)
	wantLine := `passphrase    = "p@ss\"word\\$${var.x}%%{if true}"`
	if !strings.Contains(strict, wantLine) {
		t.Errorf("expected %s in:\n%s", wantLine, strict)
	}
	if !strings.Contains(strict, "enforced = true") {
		t.Errorf("expected enforced = true in strict mode")
	}

	migrate := buildTFEncryption("pw", true)
	if !strings.Contains(migrate, `method "unencrypted" "migrate" {}`) || strings.Contains(migrate, "enforced = true") {
		t.Errorf("unexpected migrate HCL:\n%s", migrate)
	}
}

func TestAWSURIPathEncodeAndSigV4Vector(t *testing.T) {
	if got := awsURIPathEncode("bucket/a b/~c_1.tfstate"); got != "bucket/a%20b/~c_1.tfstate" {
		t.Errorf("awsURIPathEncode = %q", got)
	}

	// Independent SigV4 vector for GET /test.txt signing host;x-amz-content-sha256;x-amz-date.
	now := time.Date(2013, 5, 24, 0, 0, 0, 0, time.UTC)
	amzDate, auth := buildSigV4AuthHeader(
		"examplebucket.s3.amazonaws.com",
		"/test.txt",
		"us-east-1",
		"AKIAIOSFODNN7EXAMPLE",
		"wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
		now,
	)
	if amzDate != "20130524T000000Z" {
		t.Fatalf("amzDate = %q", amzDate)
	}
	wantSig := "df548e2ce037944d03f3e68682813b093763996d597cf890ca3d9037fd231eb4"
	if !strings.HasSuffix(auth, "Signature="+wantSig) {
		t.Errorf("SigV4 auth = %q, want signature %s", auth, wantSig)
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
		err := verifyRemoteEncrypted(t.Context(), srv.Client(), srv.URL, cfg.s3Host(), cfg, "oci/kube-oci.tfstate", now, &stdout)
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

	t.Run("non-200 error formats status cleanly without duplicate code", func(t *testing.T) {
		srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			http.Error(w, "nope", http.StatusNotFound)
		}))
		defer srv.Close()

		var stdout bytes.Buffer
		err := verifyRemoteEncrypted(t.Context(), srv.Client(), srv.URL, cfg.s3Host(), cfg, "missing.tfstate", now, &stdout)
		if err == nil || !strings.Contains(err.Error(), "HTTP 404 Not Found") || strings.Contains(err.Error(), "404 404") {
			t.Fatalf("err = %v, want single 'HTTP 404 Not Found'", err)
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
