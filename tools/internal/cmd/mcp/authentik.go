package mcp

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strconv"

	"github.com/jackie/homelab/tools/internal/repo"
)

type oauthProvider struct {
	PK       int    `json:"pk"`
	Name     string `json:"name"`
	ClientID string `json:"client_id"`
}

type oauthUser struct {
	Username string `json:"username"`
}

type idTokenClaims struct {
	PreferredUsername string `json:"preferred_username"`
	Email             string `json:"email"`
	Sub               string `json:"sub"`
	AuthTime          *int64 `json:"auth_time"`
}

// UnmarshalJSON decodes Authentik's TokenModelSerializer id_token field, which
// may be either a JSON-encoded string or a JSON object.
func (c *idTokenClaims) UnmarshalJSON(data []byte) error {
	trimmed := bytes.TrimSpace(data)
	if len(trimmed) == 0 || bytes.Equal(trimmed, []byte("null")) {
		return nil
	}
	if trimmed[0] == '"' {
		var rawStr string
		if err := json.Unmarshal(trimmed, &rawStr); err != nil {
			return nil
		}
		trimmed = bytes.TrimSpace([]byte(rawStr))
		if len(trimmed) == 0 {
			return nil
		}
	}
	if trimmed[0] != '{' {
		return nil
	}
	type rawClaims struct {
		PreferredUsername string   `json:"preferred_username"`
		Email             string   `json:"email"`
		Sub               string   `json:"sub"`
		AuthTime          *float64 `json:"auth_time"`
	}
	var parsed rawClaims
	if err := json.Unmarshal(trimmed, &parsed); err != nil {
		return nil
	}
	c.PreferredUsername = parsed.PreferredUsername
	c.Email = parsed.Email
	c.Sub = parsed.Sub
	if parsed.AuthTime != nil {
		at := int64(*parsed.AuthTime)
		c.AuthTime = &at
	}
	return nil
}

type oauthToken struct {
	PK        int           `json:"pk"`
	User      oauthUser     `json:"user"`
	IDToken   idTokenClaims `json:"id_token"`
	Expires   string        `json:"expires"`
	IsExpired bool          `json:"is_expired"`
	Revoked   bool          `json:"revoked"`
	Scope     []string      `json:"scope"`
}

type paginatedResponse[T any] struct {
	Results    []T `json:"results"`
	Pagination struct {
		Next int `json:"next"`
	} `json:"pagination"`
}

type authentikClient struct {
	baseURL    string
	token      string
	httpClient *http.Client
}

func newAuthentikClient(baseURL, token string, httpClient *http.Client) (*authentikClient, error) {
	trimmed, err := repo.ParseBaseURL(baseURL, "Authentik")
	if err != nil {
		return nil, err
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
	return repo.DoJSON(ctx, c.httpClient, repo.JSONRequest{
		Service:     "Authentik API",
		Method:      method,
		URL:         reqURL,
		DisplayPath: path,
		Headers:     map[string]string{"Authorization": "Bearer " + c.token},
		Dst:         dst,
		Secrets:     []string{c.token},
	})
}

func listPaginated[T any](ctx context.Context, c *authentikClient, path string, baseQuery url.Values) ([]T, error) {
	var items []T
	seenPages := make(map[int]bool)
	page := 1

	for {
		if seenPages[page] || page > 1000 {
			return nil, fmt.Errorf("pagination loop detected on %s at page=%d", path, page)
		}
		seenPages[page] = true

		q := baseQuery.Clone()
		if q == nil {
			q = url.Values{}
		}
		q.Set("page", strconv.Itoa(page))
		if q.Get("page_size") == "" {
			q.Set("page_size", "100")
		}

		var payload paginatedResponse[T]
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
	providers, err := listPaginated[oauthProvider](ctx, c, "/api/v3/providers/oauth2/", url.Values{"search": {providerName}})
	if err != nil {
		return 0, err
	}
	for _, item := range providers {
		if item.Name == providerName || item.ClientID == providerName {
			return item.PK, nil
		}
	}
	return 0, fmt.Errorf("OAuth2 provider %q was not found in Authentik", providerName)
}

func (c *authentikClient) listTokens(ctx context.Context, providerPK int) (refreshTokens, accessTokens []oauthToken, err error) {
	q := url.Values{"provider": {strconv.Itoa(providerPK)}}
	refreshTokens, err = listPaginated[oauthToken](ctx, c, "/api/v3/oauth2/refresh_tokens/", q)
	if err != nil {
		return nil, nil, err
	}
	accessTokens, err = listPaginated[oauthToken](ctx, c, "/api/v3/oauth2/access_tokens/", q)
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
