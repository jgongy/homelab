#!/usr/bin/env python3
"""Render Envoy htpasswd and zero-regex allowlist config for harbor-dmz-mirror."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.parse

VALID_REPO_RE = re.compile(r"^[a-z0-9._/-]+$")


def load_repos(path: Path) -> list[str]:
    """Parse and validate allowed Harbor repository paths."""
    repos: list[str] = []
    seen: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith("proxy-"):
            raise ValueError(f"Repository must start with proxy-: {line!r}")
        if "/" not in line or line.startswith("/") or line.endswith("/") or "//" in line or ".." in line:
            raise ValueError(f"Invalid repository path segments: {line!r}")
        if not VALID_REPO_RE.match(line):
            raise ValueError(f"Invalid characters in repository: {line!r}")
        if line in seen:
            raise ValueError(f"Duplicate repository entry: {line!r}")
        seen.add(line)
        repos.append(line)

    if not repos:
        raise ValueError(f"No repositories found in {path}")
    return repos


def write_htpasswd(password_path: Path, htpasswd_path: Path, robot_user: str) -> None:
    """Write Apache {SHA} htpasswd entry for Envoy basic_auth with 0600 mode."""
    password = password_path.read_text(encoding="utf-8").strip()
    if not password:
        raise ValueError(f"Empty password in {password_path}")
    digest = base64.b64encode(hashlib.sha1(password.encode("utf-8")).digest()).decode("ascii")
    htpasswd_path.write_text(f"{robot_user}:{{SHA}}{digest}\n", encoding="utf-8")
    os.chmod(htpasswd_path, 0o600)


def build_envoy_config(repos: list[str], harbor_host: str, htpasswd_envoy_path: str) -> dict:
    """Build Envoy bootstrap JSON with exact/prefix routes only."""
    basic_auth_disabled = {
        "envoy.filters.http.basic_auth": {
            "@type": "type.googleapis.com/envoy.config.route.v3.FilterConfig",
            "disabled": True,
        }
    }

    health_route = {
        "match": {
            "path": "/healthz",
            "headers": [{"name": ":method", "string_match": {"exact": "GET"}}],
        },
        "direct_response": {"status": 200, "body": {"inline_string": "ok\n"}},
        "typed_per_filter_config": basic_auth_disabled,
    }

    harbor_routes: list[dict] = [health_route]

    for method in ("GET", "HEAD"):
        harbor_routes.append(
            {
                "match": {
                    "path": "/v2/",
                    "headers": [{"name": ":method", "string_match": {"exact": method}}],
                },
                "route": {"cluster": "harbor_nginx", "timeout": "15s"},
                "typed_per_filter_config": basic_auth_disabled,
            }
        )

    # containerd sends both the unprefixed upstream repo scope and the Harbor proxy-* scope
    # sorted alphabetically; Envoy QueryParameterMatcher inspects only the first scope param.
    token_repos: list[str] = []
    seen_token_repos: set[str] = set()
    for repo in repos:
        upstream_repo = repo.split("/", 1)[1]
        for candidate in (repo, upstream_repo):
            if candidate not in seen_token_repos:
                seen_token_repos.add(candidate)
                token_repos.append(candidate)

    for scope_repo in token_repos:
        raw_scope = f"repository:{scope_repo}:pull"
        encoded_scope = urllib.parse.quote(raw_scope, safe="")
        for scope_match in (
            {"exact": raw_scope},
            {"exact": encoded_scope, "ignore_case": True},
        ):
            harbor_routes.append(
                {
                    "match": {
                        "path": "/service/token",
                        "headers": [{"name": ":method", "string_match": {"exact": "GET"}}],
                        "query_parameters": [
                            {"name": "service", "string_match": {"exact": "harbor-registry"}},
                            {"name": "scope", "string_match": scope_match},
                        ],
                    },
                    "route": {"cluster": "harbor_nginx", "timeout": "30s"},
                }
            )

    for repo in repos:
        for kind in ("manifests", "blobs"):
            for method in ("GET", "HEAD"):
                harbor_routes.append(
                    {
                        "match": {
                            "prefix": f"/v2/{repo}/{kind}/",
                            "headers": [{"name": ":method", "string_match": {"exact": method}}],
                        },
                        "route": {"cluster": "harbor_nginx", "timeout": "0s"},
                        "typed_per_filter_config": basic_auth_disabled,
                    }
                )

    deny_all_route = {
        "match": {"prefix": "/"},
        "direct_response": {"status": 403},
        "typed_per_filter_config": basic_auth_disabled,
    }
    harbor_routes.append(deny_all_route)

    return {
        "static_resources": {
            "listeners": [
                {
                    "name": "listener_http",
                    "address": {"socket_address": {"address": "::", "port_value": 8080}},
                    "filter_chains": [
                        {
                            "filters": [
                                {
                                    "name": "envoy.filters.network.http_connection_manager",
                                    "typed_config": {
                                        "@type": "type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
                                        "stat_prefix": "harbor_dmz_mirror",
                                        "normalize_path": True,
                                        "merge_slashes": True,
                                        "path_with_escaped_slashes_action": "REJECT_REQUEST",
                                        "use_remote_address": False,
                                        "http_filters": [
                                            {
                                                "name": "envoy.filters.http.basic_auth",
                                                "typed_config": {
                                                    "@type": "type.googleapis.com/envoy.extensions.filters.http.basic_auth.v3.BasicAuth",
                                                    "users": {"filename": htpasswd_envoy_path},
                                                },
                                            },
                                            {
                                                "name": "envoy.filters.http.router",
                                                "typed_config": {
                                                    "@type": "type.googleapis.com/envoy.extensions.filters.http.router.v3.Router",
                                                },
                                            },
                                        ],
                                        "route_config": {
                                            "name": "harbor_dmz_mirror_routes",
                                            "virtual_hosts": [
                                                {
                                                    "name": "harbor_dmz_mirror",
                                                    "domains": [harbor_host, f"{harbor_host}:443"],
                                                    "routes": harbor_routes,
                                                },
                                                {
                                                    "name": "health_only",
                                                    "domains": ["*"],
                                                    "routes": [health_route, deny_all_route],
                                                },
                                            ],
                                        },
                                    },
                                }
                            ]
                        }
                    ],
                }
            ],
            "clusters": [
                {
                    "name": "harbor_nginx",
                    "type": "LOGICAL_DNS",
                    "dns_lookup_family": "V6_ONLY",
                    "connect_timeout": "5s",
                    "load_assignment": {
                        "cluster_name": "harbor_nginx",
                        "endpoints": [
                            {
                                "lb_endpoints": [
                                    {
                                        "endpoint": {
                                            "address": {
                                                "socket_address": {
                                                    "address": "harbor.harbor.svc.cluster.local",
                                                    "port_value": 80,
                                                }
                                            }
                                        }
                                    }
                                ]
                            }
                        ],
                    },
                }
            ],
        }
    }


def main() -> int:
    """Render Envoy config and htpasswd into OUT_DIR."""
    repos_path = Path(os.environ.get("REPOS_PATH", "/etc/harbor-dmz-mirror/dmz-mirror-allowed-repos.txt"))
    password_path = Path(os.environ.get("PASSWORD_PATH", "/run/secrets/dmz-pull/password"))
    out_dir = Path(os.environ.get("OUT_DIR", "/rendered"))
    harbor_host = os.environ.get("HARBOR_HOST", "harbor.platform.kube.internal.jackie.gg")
    robot_user = os.environ.get("ROBOT_USER", "robot$kube-dmz-pull")
    htpasswd_envoy_path = os.environ.get("HTPASSWD_ENVOY_PATH", "/etc/envoy/rendered/htpasswd")

    out_dir.mkdir(parents=True, exist_ok=True)
    repos = load_repos(repos_path)
    write_htpasswd(password_path, out_dir / "htpasswd", robot_user)
    config = build_envoy_config(repos, harbor_host, htpasswd_envoy_path)
    (out_dir / "envoy.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"Rendered Envoy config for {len(repos)} repositories")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
