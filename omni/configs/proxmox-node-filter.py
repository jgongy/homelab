#!/usr/bin/env python3
"""Loopback Proxmox API proxy that enforces per-provider node allowlists."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from functools import partial
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import re
import ssl
import sys
from typing import Any
from urllib.parse import quote, unquote, urlsplit

MAX_REQUEST_BODY_BYTES = 1024 * 1024 * 1024  # 1 GiB limit for ISO uploads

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


class RequestValidationError(Exception):
    """Structured HTTP validation error returned directly by the proxy."""

    def __init__(self, status: int, field: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.field = field
        self.message = message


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


def _has_control_or_backslash(value: str) -> bool:
    return "\\" in value or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _extract_connection_tokens(headers: Iterable[tuple[str, str]]) -> set[str]:
    tokens: set[str] = set()
    for key, value in headers:
        if key.lower() == "connection":
            for item in value.split(","):
                token = item.strip().lower()
                if token:
                    tokens.add(token)
    return tokens


def parse_route_request(raw_target: str) -> tuple[str, list[str], str]:
    """Validate and canonicalize /<route>/api2/json... into (route_name, api_segments, query)."""
    if not raw_target.startswith("/") or _has_control_or_backslash(raw_target):
        raise RequestValidationError(400, "path", "request target must be a clean origin-form path")

    parsed = urlsplit(raw_target)
    if parsed.scheme or parsed.netloc or parsed.fragment:
        raise RequestValidationError(400, "path", "absolute URIs and fragments are not permitted")
    if "//" in parsed.path:
        raise RequestValidationError(400, "path", "empty path segments are not permitted")

    path = parsed.path[:-1] if len(parsed.path) > 1 and parsed.path.endswith("/") else parsed.path
    if path == "/":
        raise RequestValidationError(404, "route", "invalid Proxmox provider route")

    decoded_segments: list[str] = []
    for raw_seg in path[1:].split("/"):
        if not raw_seg:
            raise RequestValidationError(400, "path", "empty path segments are not permitted")
        if re.search(r"%(?![0-9a-fA-F]{2})", raw_seg):
            raise RequestValidationError(400, "path", "malformed percent encoding in path")
        if re.search(r"%(?:2f|5c|00)", raw_seg, re.IGNORECASE):
            raise RequestValidationError(400, "path", "encoded delimiters and NUL bytes are not permitted")

        decoded = unquote(raw_seg)
        if decoded in {"", ".", ".."} or "/" in decoded or _has_control_or_backslash(decoded):
            raise RequestValidationError(400, "path", "path traversal or invalid character in path segment")
        decoded_segments.append(decoded)

    if len(decoded_segments) < 3 or decoded_segments[1:3] != ["api2", "json"]:
        raise RequestValidationError(404, "route", "invalid Proxmox provider route")

    return decoded_segments[0], decoded_segments[1:], parsed.query


def extract_target_node(api_segments: list[str]) -> str | None:
    """Return the node segment when api_segments targets /api2/json/nodes/<node>(/...)."""
    if len(api_segments) >= 4 and api_segments[2] == "nodes":
        return api_segments[3]
    return None


def is_cross_node_task_read(method: str, api_segments: list[str]) -> bool:
    """Allow read-only UPID task status/log polling on non-allowlisted nodes.

    When HAProxy routes a storage upload for an allowlisted node through another
    Proxmox cluster node, Proxmox runs an imgcopy task on that receiving node and
    returns its UPID. Proxmox enforces task-owner RBAC server-side on the token,
    so allowing GET/HEAD on /nodes/<node>/tasks/UPID:.../(status|log) unblocks
    task polling without opening disallowed-node writes or task listings.
    """
    if method not in {"GET", "HEAD"}:
        return False
    if len(api_segments) != 7 or api_segments[:3] != ["api2", "json", "nodes"]:
        return False
    if api_segments[3] in {"", ".", ".."} or api_segments[4] != "tasks":
        return False
    upid = api_segments[5]
    return (
        upid.startswith("UPID:")
        and "/" not in upid
        and ".." not in upid
        and api_segments[6] in {"status", "log"}
    )


def filter_response_payload(api_segments: list[str], payload: Any, allowed_nodes: frozenset[str]) -> Any:
    """Restrict node listings in Proxmox JSON responses to allowed_nodes."""
    if not isinstance(payload, dict):
        return payload
    data = payload.get("data")
    if not isinstance(data, list):
        return payload

    if api_segments == ["api2", "json", "nodes"]:
        filtered = [
            entry
            for entry in data
            if isinstance(entry, dict) and entry.get("node") in allowed_nodes
        ]
        return {**payload, "data": filtered}

    if api_segments == ["api2", "json", "cluster", "resources"]:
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

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(self.config.timeout_seconds)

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
        try:
            route_name, api_segments, query = parse_route_request(self.path)
        except RequestValidationError as exc:
            self._send_json_error(exc.status, exc.field, exc.message)
            return

        route = self.config.routes.get(route_name)
        if route is None:
            self._send_json_error(404, "route", f"unknown provider route {route_name!r}")
            return

        api_path = "/" + "/".join(api_segments)
        target_node = extract_target_node(api_segments)
        if (
            target_node is not None
            and target_node not in route.allowed_nodes
            and not is_cross_node_task_read(self.command, api_segments)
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

        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json_error(400, "transfer-encoding", "Transfer-Encoding is not supported")
            return

        content_length_values = self.headers.get_all("Content-Length", [])
        req_body: bytes | None = None
        if len(content_length_values) > 1:
            self._send_json_error(400, "content-length", "multiple Content-Length headers are not permitted")
            return
        if len(content_length_values) == 1:
            raw_cl = content_length_values[0].strip()
            if not raw_cl.isdigit():
                self._send_json_error(400, "content-length", "invalid Content-Length header")
                return
            try:
                content_length = int(raw_cl)
            except ValueError:
                self._send_json_error(400, "content-length", "invalid Content-Length header")
                return
            if content_length > MAX_REQUEST_BODY_BYTES:
                self._send_json_error(413, "content-length", "request body exceeds maximum allowed size")
                return
            if content_length > 0:
                req_body = self.rfile.read(content_length)
                if len(req_body) != content_length:
                    self._send_json_error(400, "content-length", "incomplete request body")
                    return
            else:
                req_body = b""

        req_items = list(self.headers.items())
        req_skip_headers = HOP_BY_HOP_HEADERS | _extract_connection_tokens(req_items) | {"host", "accept-encoding"}
        forward_headers: dict[str, str] = {}
        for key, value in req_items:
            if key.lower() in req_skip_headers:
                continue
            forward_headers[key] = value
        # Request uncompressed upstream payloads so node listings can be inspected and filtered cleanly.
        forward_headers["Accept-Encoding"] = "identity"

        encoded_api_path = "/" + "/".join(quote(seg, safe=":@!._-~") for seg in api_segments)
        upstream_target = f"{self.config.upstream_base_path}{encoded_api_path}"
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

        if (
            self.command == "GET"
            and resp_status == 200
            and api_segments in (["api2", "json", "nodes"], ["api2", "json", "cluster", "resources"])
        ):
            try:
                decoded = json.loads(resp_body.decode("utf-8"))
                filtered = filter_response_payload(api_segments, decoded, route.allowed_nodes)
                resp_body = json.dumps(filtered, separators=(",", ":")).encode("utf-8")
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                logging.error("Failed to filter JSON payload for %s: %s", api_path, exc)
                self._send_json_error(502, "upstream", "invalid JSON from Proxmox API")
                return

        resp_skip_headers = HOP_BY_HOP_HEADERS | _extract_connection_tokens(resp_headers)
        self.send_response(resp_status, resp_reason)
        for key, value in resp_headers:
            if key.lower() in resp_skip_headers:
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
