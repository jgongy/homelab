#!/usr/bin/env python3
"""Render Envoy TCP relay configuration for vpn-egress from mounted OpenBao secret files."""

from __future__ import annotations

import json
import os
from pathlib import Path

SECRETS_DIR = Path(os.environ.get("UPSTREAMS_DIR", "/run/secrets/upstreams"))
OUTPUT_PATH = Path(os.environ.get("OUTPUT_PATH", "/etc/envoy/envoy.yaml"))

ENDPOINTS = (
    ("mntrx", 13331),
    ("p2b", 13332),
)


def read_host_and_port(name: str) -> tuple[str, int]:
    """Read and validate upstream hostname and TCP port from mounted secrets."""
    host_path = SECRETS_DIR / f"{name}_pool_host"
    port_path = SECRETS_DIR / f"{name}_pool_port"
    host = host_path.read_text(encoding="utf-8").strip()
    if not host or any(ch.isspace() for ch in host):
        raise RuntimeError(f"Invalid hostname in {host_path}")
    port_raw = port_path.read_text(encoding="utf-8").strip()
    port = int(port_raw)
    if port < 1 or port > 65535:
        raise RuntimeError(f"Port out of range in {port_path}: {port}")
    return host, port


def build_config() -> dict:
    """Build Envoy static_resources JSON (valid YAML 1.2) using DoT localhost resolver."""
    listeners = [
        {
            "name": "listener_health",
            "address": {
                "socket_address": {
                    "address": "::",
                    "ipv4_compat": True,
                    "port_value": 8081,
                }
            },
            "filter_chains": [
                {
                    "filters": [
                        {
                            "name": "envoy.filters.network.http_connection_manager",
                            "typed_config": {
                                "@type": "type.googleapis.com/envoy.extensions.filters.network.http_connection_manager.v3.HttpConnectionManager",
                                "stat_prefix": "vpn_egress_health",
                                "http_filters": [
                                    {
                                        "name": "envoy.filters.http.router",
                                        "typed_config": {
                                            "@type": "type.googleapis.com/envoy.extensions.filters.http.router.v3.Router"
                                        },
                                    }
                                ],
                                "route_config": {
                                    "name": "health_routes",
                                    "virtual_hosts": [
                                        {
                                            "name": "health",
                                            "domains": ["*"],
                                            "routes": [
                                                {
                                                    "match": {"path": "/healthz"},
                                                    "direct_response": {
                                                        "status": 200,
                                                        "body": {"inline_string": "ok\n"},
                                                    },
                                                }
                                            ],
                                        }
                                    ],
                                },
                            },
                        }
                    ]
                }
            ],
        }
    ]
    clusters = []

    for name, listen_port in ENDPOINTS:
        host, target_port = read_host_and_port(name)
        cluster_name = f"upstream_{name}"
        listeners.append(
            {
                "name": f"listener_{name}",
                "address": {
                    "socket_address": {
                        "address": "::",
                        "ipv4_compat": True,
                        "port_value": listen_port,
                    }
                },
                "filter_chains": [
                    {
                        "filters": [
                            {
                                "name": "envoy.filters.network.tcp_proxy",
                                "typed_config": {
                                    "@type": "type.googleapis.com/envoy.extensions.filters.network.tcp_proxy.v3.TcpProxy",
                                    "stat_prefix": f"{name}_tcp",
                                    "cluster": cluster_name,
                                    "idle_timeout": "3600s",
                                },
                            }
                        ]
                    }
                ],
            }
        )
        clusters.append(
            {
                "name": cluster_name,
                "type": "LOGICAL_DNS",
                "dns_lookup_family": "AUTO",
                "connect_timeout": "10s",
                "typed_dns_resolver_config": {
                    "name": "envoy.network.dns_resolver.cares",
                    "typed_config": {
                        "@type": "type.googleapis.com/envoy.extensions.network.dns_resolver.cares.v3.CaresDnsResolverConfig",
                        "resolvers": [
                            {
                                "socket_address": {
                                    "address": "127.0.0.1",
                                    "port_value": 53,
                                }
                            }
                        ],
                    },
                },
                "load_assignment": {
                    "cluster_name": cluster_name,
                    "endpoints": [
                        {
                            "lb_endpoints": [
                                {
                                    "endpoint": {
                                        "address": {
                                            "socket_address": {
                                                "address": host,
                                                "port_value": target_port,
                                            }
                                        }
                                    }
                                }
                            ]
                        }
                    ],
                },
            }
        )

    return {"static_resources": {"listeners": listeners, "clusters": clusters}}


def main() -> int:
    """Write validated Envoy configuration file without shell wrappers."""
    cfg = build_config()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
