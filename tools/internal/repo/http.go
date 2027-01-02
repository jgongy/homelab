package repo

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
)

const defaultMaxJSONResponseBytes = 4 << 20

// ParseBaseURL trims and validates an http or https base URL without query or
// fragment components.
func ParseBaseURL(rawURL, service string) (string, error) {
	trimmed := strings.TrimRight(strings.TrimSpace(rawURL), "/")
	parsed, err := url.Parse(trimmed)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" || parsed.RawQuery != "" || parsed.Fragment != "" {
		return "", fmt.Errorf("invalid %s base URL %q", service, rawURL)
	}
	return trimmed, nil
}

// JSONRequest configures an HTTP JSON request executed by DoJSON.
type JSONRequest struct {
	Service          string
	Method           string
	URL              string
	DisplayPath      string
	Headers          map[string]string
	Payload          any
	Dst              any
	Secrets          []string
	MaxResponseBytes int64
}

// DoJSON sends a JSON HTTP request, checks for a 2xx response, scrubs secret
// values from any errors, zeroes transient request/response buffers, and
// optionally unmarshals the response body into req.Dst.
func DoJSON(ctx context.Context, httpClient *http.Client, req JSONRequest) error {
	var body io.Reader
	if req.Payload != nil {
		raw, err := json.Marshal(req.Payload)
		if err != nil {
			return fmt.Errorf("marshaling %s request body: %w", req.Service, err)
		}
		defer clear(raw)
		body = bytes.NewReader(raw)
	}

	httpReq, err := http.NewRequestWithContext(ctx, req.Method, req.URL, body)
	if err != nil {
		return fmt.Errorf("building %s %s %s request: %w", req.Service, req.Method, req.DisplayPath, err)
	}
	httpReq.Header.Set("Accept", "application/json")
	if req.Payload != nil {
		httpReq.Header.Set("Content-Type", "application/json")
	}
	for k, v := range req.Headers {
		if v != "" {
			httpReq.Header.Set(k, v)
		}
	}

	resp, err := httpClient.Do(httpReq)
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("%s %s %s: %w", req.Service, req.Method, req.DisplayPath, ctx.Err())
		}
		return fmt.Errorf("%s %s %s: %s", req.Service, req.Method, req.DisplayPath, Sanitize(err.Error(), req.Secrets...))
	}
	defer resp.Body.Close()

	maxBytes := req.MaxResponseBytes
	if maxBytes <= 0 {
		maxBytes = defaultMaxJSONResponseBytes
	}
	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, maxBytes))
	defer clear(respBytes)
	if err != nil {
		if ctx.Err() != nil {
			return fmt.Errorf("reading %s %s %s response: %w", req.Service, req.Method, req.DisplayPath, ctx.Err())
		}
		return fmt.Errorf("reading %s %s %s response: %s", req.Service, req.Method, req.DisplayPath, Sanitize(err.Error(), req.Secrets...))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		detail := TruncateUTF8(strings.TrimSpace(Sanitize(string(respBytes), req.Secrets...)), 200)
		return fmt.Errorf("%s %s %s failed with HTTP %d: %s", req.Service, req.Method, req.DisplayPath, resp.StatusCode, detail)
	}
	if req.Dst == nil || len(bytes.TrimSpace(respBytes)) == 0 {
		return nil
	}
	if err := json.Unmarshal(respBytes, req.Dst); err != nil {
		return fmt.Errorf("decoding %s %s %s response: %s", req.Service, req.Method, req.DisplayPath, Sanitize(err.Error(), req.Secrets...))
	}
	return nil
}
