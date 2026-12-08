#!/usr/bin/env python3
"""Loopback Proxmox API proxy that enforces per-provider node allowlists."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from functools import partial
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import ssl
import sys
from typing import Any
from urllib.parse import unquote, urlsplit

HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-length",
    }
)


@dataclass(frozen=True)
class RouteRule:
    """Allowed Proxmox nodes for a single Omni provider route."""

    name: str
    allowed_nodes: frozenset[str]


@dataclass(frozen=True)
class ProxyConfig:
    """Runtime configuration loaded from JSON."""

    listen_host: str
    listen_port: int
    upstream_host: str
    upstream_port: int
    upstream_base_path: str
    ca_file: str
    timeout_seconds: float
    routes: dict[str, RouteRule]

    @classmethod
    def from_file(cls, path: Path) -> ProxyConfig:
        raw = json.loads(path.read_text(encoding="utf-8"))

        listen = str(raw.get("listen", "127.0.0.1:8006"))
        host, _, port_str = listen.rpartition(":")
        if not host or not port_str:
            raise ValueError(f"Invalid listen address: {listen!r}")
        listen_port = int(port_str)

        parsed = urlsplit(str(raw["upstream"]))
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError(f"Upstream must be an https:// URL: {raw['upstream']!r}")
        upstream_port = parsed.port or 443
        base_path = parsed.path.rstrip("/")
        if base_path.endswith("/api2/json"):
            base_path = base_path[: -len("/api2/json")]

        routes: dict[str, RouteRule] = {}
        for route_name, route_cfg in raw.get("routes", {}).items():
            allowed = frozenset(str(node) for node in route_cfg.get("allowed_nodes", []))
            if not allowed:
                raise ValueError(f"Route {route_name!r} must configure non-empty allowed_nodes")
            routes[str(route_name)] = RouteRule(name=str(route_name), allowed_nodes=allowed)

        return cls(
            listen_host=host,
            listen_port=listen_port,
            upstream_host=parsed.hostname,
            upstream_port=upstream_port,
            upstream_base_path=base_path,
            ca_file=str(raw.get("ca_file", "/etc/ssl/certs/ca-certificates.crt")),
            timeout_seconds=float(raw.get("timeout_seconds", 120.0)),
            routes=routes,
        )


def parse_route_request(raw_target: str) -> tuple[str, str, str] | None:
    """Split /<route>/api2/json... into (route_name, api_path, query)."""
    parsed = urlsplit(raw_target)
    path = parsed.path
    if not path.startswith("/"):
        return None
    segments = path[1:].split("/", 1)
    if len(segments) != 2:
        return None
    route_name, rest = segments
    api_path = f"/{rest}"
    if api_path != "/api2/json" and not api_path.startswith("/api2/json/"):
        return None
    return route_name, api_path, parsed.query


def extract_target_node(api_path: str) -> str | None:
    """Return the node segment when api_path targets /api2/json/nodes/<node>(/...)."""
    subpath = api_path[len("/api2/json") :]
    parts = [part for part in subpath.split("/") if part]
    if len(parts) >= 2 and parts[0] == "nodes":
        return parts[1]
    return None


def is_cross_node_task_read(method: str, api_path: str) -> bool:
    """Allow read-only UPID task status/log polling on non-allowlisted nodes.

    When HAProxy routes a storage upload for an allowlisted node through another
    Proxmox cluster node, Proxmox runs an imgcopy task on that receiving node and
    returns its UPID. Proxmox enforces task-owner RBAC server-side on the token,
    so allowing GET/HEAD on /nodes/<node>/tasks/UPID:.../(status|log) unblocks
    task polling without opening disallowed-node writes or task listings.
    """
    if method not in {"GET", "HEAD"}:
        return False
    subpath = api_path[len("/api2/json") :]
    parts = [part for part in subpath.split("/") if part]
    if len(parts) != 5 or parts[0] != "nodes" or parts[1] in {".", ".."} or parts[2] != "tasks":
        return False
    upid = unquote(parts[3])
    return (
        upid.startswith("UPID:")
        and "/" not in upid
        and ".." not in upid
        and parts[4] in {"status", "log"}
    )


def filter_response_payload(api_path: str, payload: Any, allowed_nodes: frozenset[str]) -> Any:
    """Restrict node listings in Proxmox JSON responses to allowed_nodes."""
    if not isinstance(payload, dict):
        return payload
    data = payload.get("data")
    if not isinstance(data, list):
        return payload

    normalized = api_path.rstrip("/")
    if normalized == "/api2/json/nodes":
        filtered = [
            entry
            for entry in data
            if isinstance(entry, dict) and entry.get("node") in allowed_nodes
        ]
        return {**payload, "data": filtered}

    if normalized == "/api2/json/cluster/resources":
        filtered = [
            entry
            for entry in data
            if not (
                isinstance(entry, dict)
                and entry.get("type") in {"node", "storage"}
                and entry.get("node") not in allowed_nodes
            )
        ]
        return {**payload, "data": filtered}

    return payload


class NodeFilterHandler(BaseHTTPRequestHandler):
    """HTTP proxy handler enforcing per-route Proxmox node allowlists."""

    protocol_version = "HTTP/1.1"

    def __init__(self, *args: Any, config: ProxyConfig, ssl_context: ssl.SSLContext, **kwargs: Any) -> None:
        self.config = config
        self.ssl_context = ssl_context
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Suppress default stderr HTTP logging; explicit request logging avoids sensitive header exposure.
        return

    def _send_json_error(self, status: int, field: str, message: str) -> None:
        body = json.dumps({"data": None, "errors": {field: message}}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json;charset=UTF-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle_request(self) -> None:
        parsed = parse_route_request(self.path)
        if parsed is None:
            self._send_json_error(404, "route", "invalid Proxmox provider route")
            return

        route_name, api_path, query = parsed
        route = self.config.routes.get(route_name)
        if route is None:
            self._send_json_error(404, "route", f"unknown provider route {route_name!r}")
            return

        target_node = extract_target_node(api_path)
        if (
            target_node is not None
            and target_node not in route.allowed_nodes
            and not is_cross_node_task_read(self.command, api_path)
        ):
            logging.warning(
                "Blocked %s %s for route %s (node %s not in allowlist)",
                self.command,
                api_path,
                route_name,
                target_node,
            )
            self._send_json_error(
                403,
                "node",
                f"node {target_node!r} is not permitted for provider {route_name!r}",
            )
            return

        content_length_raw = self.headers.get("Content-Length")
        req_body: bytes | None = None
        if content_length_raw is not None:
            content_length = int(content_length_raw)
            req_body = self.rfile.read(content_length) if content_length > 0 else b""

        forward_headers: dict[str, str] = {}
        for key, value in self.headers.items():
            lower = key.lower()
            if lower in HOP_BY_HOP_HEADERS or lower in {"host", "accept-encoding"}:
                continue
            forward_headers[key] = value
        # Request uncompressed upstream payloads so node listings can be inspected and filtered cleanly.
        forward_headers["Accept-Encoding"] = "identity"

        upstream_target = f"{self.config.upstream_base_path}{api_path}"
        if query:
            upstream_target = f"{upstream_target}?{query}"

        conn: http.client.HTTPSConnection | None = None
        try:
            conn = http.client.HTTPSConnection(
                self.config.upstream_host,
                self.config.upstream_port,
                timeout=self.config.timeout_seconds,
                context=self.ssl_context,
            )
            conn.request(self.command, upstream_target, body=req_body, headers=forward_headers)
            resp = conn.getresponse()
            resp_body = resp.read()
            resp_status = resp.status
            resp_reason = resp.reason
            resp_headers = list(resp.getheaders())
        except Exception as exc:
            logging.error("Upstream Proxmox request failed for %s %s: %s", self.command, api_path, exc)
            self._send_json_error(502, "upstream", "failed to reach Proxmox API")
            return
        finally:
            if conn is not None:
                conn.close()

        normalized = api_path.rstrip("/")
        if (
            self.command == "GET"
            and resp_status == 200
            and normalized in {"/api2/json/nodes", "/api2/json/cluster/resources"}
        ):
            try:
                decoded = json.loads(resp_body.decode("utf-8"))
                filtered = filter_response_payload(api_path, decoded, route.allowed_nodes)
                resp_body = json.dumps(filtered, separators=(",", ":")).encode("utf-8")
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                logging.error("Failed to filter JSON payload for %s: %s", api_path, exc)
                self._send_json_error(502, "upstream", "invalid JSON from Proxmox API")
                return

        self.send_response(resp_status, resp_reason)
        for key, value in resp_headers:
            if key.lower() in HOP_BY_HOP_HEADERS:
                continue
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(resp_body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD" and resp_body:
            self.wfile.write(resp_body)

    def do_GET(self) -> None:
        self._handle_request()

    def do_POST(self) -> None:
        self._handle_request()

    def do_PUT(self) -> None:
        self._handle_request()

    def do_DELETE(self) -> None:
        self._handle_request()

    def do_HEAD(self) -> None:
        self._handle_request()


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server allowing immediate restart without TIME_WAIT bind errors."""

    allow_reuse_address = True
    daemon_threads = True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Proxmox API loopback node-allowlist proxy")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("/etc/omni/proxmox-node-filter.json"),
        help="Path to JSON proxy configuration file",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(message)s",
    )

    config = ProxyConfig.from_file(args.config)
    ssl_context = ssl.create_default_context(cafile=config.ca_file)
    handler_cls = partial(NodeFilterHandler, config=config, ssl_context=ssl_context)
    server = ReusableThreadingHTTPServer((config.listen_host, config.listen_port), handler_cls)

    logging.info(
        "Listening on http://%s:%d -> https://%s:%d%s for routes=%s",
        config.listen_host,
        config.listen_port,
        config.upstream_host,
        config.upstream_port,
        config.upstream_base_path,
        sorted(config.routes.keys()),
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
