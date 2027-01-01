#!/usr/bin/env python3
"""Fail-closed loopback OIDC discovery/JWKS stub for cold Omni bootstrapping before Authentik is live."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8443


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server allowing immediate restart without TIME_WAIT bind errors."""

    allow_reuse_address = True
    daemon_threads = True


def build_discovery(base_url: str) -> dict:
    """Build minimal OIDC discovery metadata pointing auth/token/userinfo back to the stub."""
    issuer = f"{base_url}/oidc"
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/authorize",
        "token_endpoint": f"{issuer}/token",
        "jwks_uri": f"{issuer}/jwks",
        "userinfo_endpoint": f"{issuer}/userinfo",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256", "ES256"],
        "scopes_supported": ["openid", "profile", "email", "groups"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
        "claims_supported": ["sub", "email", "email_verified", "name", "groups"],
    }


def make_handler(discovery: dict) -> type[BaseHTTPRequestHandler]:
    """Create request handler serving discovery/empty JWKS and failing closed elsewhere."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            sys.stderr.write(f"[omni-oidc-bootstrap-stub] {self.address_string()} - {fmt % args}\n")

        def _send_json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _deny(self) -> None:
            self._send_json(
                403,
                {
                    "error": "access_denied",
                    "error_description": "Bootstrap OIDC stub denies interactive login.",
                },
            )

        def _handle_read(self) -> None:
            path = urlsplit(self.path).path.rstrip("/")
            if path == "/oidc/.well-known/openid-configuration":
                self._send_json(200, discovery)
                return
            if path == "/oidc/jwks":
                self._send_json(200, {"keys": []})
                return
            self._deny()

        def do_GET(self) -> None:
            self._handle_read()

        def do_HEAD(self) -> None:
            self._handle_read()

        def do_POST(self) -> None:
            self._deny()

    return Handler


def main() -> int:
    """Parse optional bind host/port and serve the fail-closed OIDC bootstrap stub."""
    if len(sys.argv) not in (1, 3):
        sys.stderr.write("Usage: omni-oidc-bootstrap-stub [bind_host bind_port]\n")
        return 2
    host = sys.argv[1] if len(sys.argv) == 3 else DEFAULT_HOST
    port = int(sys.argv[2]) if len(sys.argv) == 3 else DEFAULT_PORT
    discovery = build_discovery(f"http://{host}:{port}")
    server = ReusableThreadingHTTPServer((host, port), make_handler(discovery))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
