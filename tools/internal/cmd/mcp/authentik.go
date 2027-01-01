package mcp

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"github.com/jackie/homelab/tools/internal/repo"
)

type authentikClient struct {
	baseURL    string
	token      string
	httpClient *http.Client
}

func newAuthentikClient(baseURL, token string, httpClient *http.Client) (*authentikClient, error) {
	trimmed := strings.TrimRight(strings.TrimSpace(baseURL), "/")
	parsed, err := url.Parse(trimmed)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" {
		return nil, fmt.Errorf("invalid Authentik base URL %q", baseURL)
	}
	return &authentikClient{
		baseURL:    trimmed,
		token:      token,
		httpClient: httpClient,
	}, nil
}

func (c *authentikClient) requestJSON(ctx context.Context, method, path string, query url.Values, dst any) error {
	reqURL := c.baseURL + path
	if len(query) > 0 {
		reqURL += "?" + query.Encode()
	}
	req, err := http.NewRequestWithContext(ctx, method, reqURL, nil)
	if err != nil {
		return fmt.Errorf("building Authentik %s %s request: %w", method, path, err)
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("Accept", "application/json")

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("Authentik API %s %s failed: %s", method, path, repo.Sanitize(err.Error(), c.token))
	}
	defer resp.Body.Close()

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return fmt.Errorf("reading Authentik API %s %s response: %s", method, path, repo.Sanitize(err.Error(), c.token))
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		detail := strings.TrimSpace(repo.Sanitize(string(body), c.token))
		if len(detail) > 200 {
			detail = detail[:200]
		}
		return fmt.Errorf("Authentik API %s %s failed with HTTP %d: %s", method, path, resp.StatusCode, detail)
	}
	if dst == nil || len(bytes.TrimSpace(body)) == 0 {
		return nil
	}
	if err := json.Unmarshal(body, dst); err != nil {
		return fmt.Errorf("decoding Authentik API %s %s response: %s", method, path, repo.Sanitize(err.Error(), c.token))
	}
	return nil
}

func (c *authentikClient) listPaginated(ctx context.Context, path string, baseQuery url.Values) ([]map[string]any, error) {
	var items []map[string]any
	seenPages := make(map[int]bool)
	page := 1

	for {
		if seenPages[page] || page > 1000 {
			return nil, fmt.Errorf("pagination loop detected on %s at page=%d", path, page)
		}
		seenPages[page] = true

		q := url.Values{}
		for k, vals := range baseQuery {
			for _, v := range vals {
				q.Add(k, v)
			}
		}
		q.Set("page", strconv.Itoa(page))
		if q.Get("page_size") == "" {
			q.Set("page_size", "100")
		}

		var payload struct {
			Results    []map[string]any `json:"results"`
			Pagination struct {
				Next int `json:"next"`
			} `json:"pagination"`
		}
		if err := c.requestJSON(ctx, http.MethodGet, path, q, &payload); err != nil {
			return nil, err
		}
		items = append(items, payload.Results...)
		if payload.Pagination.Next <= 0 {
			break
		}
		page = payload.Pagination.Next
	}
	return items, nil
}

func (c *authentikClient) findProviderPK(ctx context.Context, providerName string) (int, error) {
	providers, err := c.listPaginated(ctx, "/api/v3/providers/oauth2/", url.Values{"search": {providerName}})
	if err != nil {
		return 0, err
	}
	for _, item := range providers {
		name, _ := item["name"].(string)
		clientID, _ := item["client_id"].(string)
		if name == providerName || clientID == providerName {
			if pk, ok := asInt(item["pk"]); ok {
				return pk, nil
			}
		}
	}
	return 0, fmt.Errorf("OAuth2 provider %q was not found in Authentik", providerName)
}

func (c *authentikClient) listTokens(ctx context.Context, providerPK int) (refreshTokens, accessTokens []map[string]any, err error) {
	q := url.Values{"provider": {strconv.Itoa(providerPK)}}
	refreshTokens, err = c.listPaginated(ctx, "/api/v3/oauth2/refresh_tokens/", q)
	if err != nil {
		return nil, nil, err
	}
	accessTokens, err = c.listPaginated(ctx, "/api/v3/oauth2/access_tokens/", q)
	if err != nil {
		return nil, nil, err
	}
	return refreshTokens, accessTokens, nil
}

func (c *authentikClient) deleteRefreshToken(ctx context.Context, pk int) error {
	return c.requestJSON(ctx, http.MethodDelete, fmt.Sprintf("/api/v3/oauth2/refresh_tokens/%d/", pk), nil, nil)
}

func (c *authentikClient) deleteAccessToken(ctx context.Context, pk int) error {
	return c.requestJSON(ctx, http.MethodDelete, fmt.Sprintf("/api/v3/oauth2/access_tokens/%d/", pk), nil, nil)
}

func asInt(v any) (int, bool) {
	switch n := v.(type) {
	case int:
		return n, true
	case int64:
		return int(n), true
	case float64:
		return int(n), true
	case json.Number:
		parsed, err := n.Int64()
		if err == nil {
			return int(parsed), true
		}
	}
	return 0, false
}
