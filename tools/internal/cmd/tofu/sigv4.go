package tofu

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

const (
	emptyPayloadSHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
	maxStateBytes      = 64 << 20
)

func hmacSHA256(key []byte, msg string) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write([]byte(msg))
	return mac.Sum(nil)
}

func awsURIPathEncode(path string) string {
	var b strings.Builder
	for i := 0; i < len(path); i++ {
		c := path[i]
		isUnreserved := (c >= 'A' && c <= 'Z') ||
			(c >= 'a' && c <= 'z') ||
			(c >= '0' && c <= '9') ||
			c == '-' || c == '_' || c == '.' || c == '~' || c == '/'
		if isUnreserved {
			b.WriteByte(c)
		} else {
			fmt.Fprintf(&b, "%%%02X", c)
		}
	}
	return b.String()
}

func buildSigV4AuthHeader(host, encodedPath, region, accessKeyID, secretAccessKey string, now time.Time) (amzDate, authHeader string) {
	canonicalHost := strings.ToLower(strings.TrimSpace(host))
	amzDate = now.UTC().Format("20060102T150405Z")
	dateStamp := now.UTC().Format("20060102")

	canonicalHeaders := fmt.Sprintf("host:%s\nx-amz-content-sha256:%s\nx-amz-date:%s\n", canonicalHost, emptyPayloadSHA256, amzDate)
	const signedHeaders = "host;x-amz-content-sha256;x-amz-date"
	canonicalRequest := fmt.Sprintf("GET\n%s\n\n%s\n%s\n%s", encodedPath, canonicalHeaders, signedHeaders, emptyPayloadSHA256)

	crHash := sha256.Sum256([]byte(canonicalRequest))
	credentialScope := fmt.Sprintf("%s/%s/s3/aws4_request", dateStamp, region)
	stringToSign := fmt.Sprintf("AWS4-HMAC-SHA256\n%s\n%s\n%s", amzDate, credentialScope, hex.EncodeToString(crHash[:]))

	kDate := hmacSHA256([]byte("AWS4"+secretAccessKey), dateStamp)
	kRegion := hmacSHA256(kDate, region)
	kService := hmacSHA256(kRegion, "s3")
	kSigning := hmacSHA256(kService, "aws4_request")
	sig := hex.EncodeToString(hmacSHA256(kSigning, stringToSign))

	authHeader = fmt.Sprintf(
		"AWS4-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s",
		accessKeyID, credentialScope, signedHeaders, sig,
	)
	return amzDate, authHeader
}

func verifyRemoteEncrypted(ctx context.Context, httpClient *http.Client, endpointBase, host string, cfg backendConfig, objectKey string, now time.Time, stdout io.Writer) error {
	normalizedKey := strings.TrimLeft(objectKey, "/")
	if normalizedKey == "" {
		return fmt.Errorf("object key %q must not be empty", objectKey)
	}
	encodedPath := "/" + awsURIPathEncode(cfg.Bucket+"/"+normalizedKey)
	reqURL := strings.TrimRight(endpointBase, "/") + encodedPath

	amzDate, authHeader := buildSigV4AuthHeader(host, encodedPath, cfg.Region, cfg.AccessKeyID, cfg.SecretAccessKey, now)

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, reqURL, nil)
	if err != nil {
		return fmt.Errorf("%s: building S3 request: %w", normalizedKey, err)
	}
	req.Host = strings.ToLower(strings.TrimSpace(host))
	req.Header.Set("x-amz-content-sha256", emptyPayloadSHA256)
	req.Header.Set("x-amz-date", amzDate)
	req.Header.Set("Authorization", authHeader)

	resp, err := httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("%s: fetching remote state: %w", normalizedKey, err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		return fmt.Errorf("%s: HTTP %s", normalizedKey, resp.Status)
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxStateBytes))
	if err != nil {
		return fmt.Errorf("%s: reading remote state body: %w", normalizedKey, err)
	}
	return verifyRemoteStateDocument(normalizedKey, body, stdout)
}
