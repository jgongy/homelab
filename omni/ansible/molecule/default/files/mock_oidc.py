#!/usr/bin/env python3
"""Minimal HTTPS mock of an OIDC discovery and JWKS endpoint for Molecule tests."""

from __future__ import annotations

import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ISSUER = "https://mocks.omni.test:8443/oidc"

DISCOVERY_DOCUMENT = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/authorize",
    "token_endpoint": f"{ISSUER}/token",
    "jwks_uri": f"{ISSUER}/jwks",
    "userinfo_endpoint": f"{ISSUER}/userinfo",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256", "ES256"],
    "scopes_supported": ["openid", "profile", "email", "groups"],
    "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
    "claims_supported": ["sub", "email", "email_verified", "name", "groups"],
}


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    """Threaded HTTPS server allowing immediate restart without TIME_WAIT bind errors."""

    allow_reuse_address = True
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    """Serve OIDC discovery metadata and an empty JWKS document over HTTPS."""

    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write(f"[mock-oidc] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _handle_get(self) -> None:
        path = urlsplit(self.path).path.rstrip("/")
        if path == "/oidc/.well-known/openid-configuration":
            self._send_json(200, DISCOVERY_DOCUMENT)
            return
        if path == "/oidc/jwks":
            self._send_json(200, {"keys": []})
            return
        self._send_json(404, {"error": "not_found"})

    def do_GET(self) -> None:
        self._handle_get()

    def do_HEAD(self) -> None:
        self._handle_get()


def main() -> int:
    if len(sys.argv) != 3:
        sys.stderr.write("Usage: mock_oidc.py <cert_path> <key_path>\n")
        return 2
    cert_path, key_path = sys.argv[1], sys.argv[2]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_path, key_path)
    server = ReusableThreadingHTTPServer(("0.0.0.0", 8443), Handler)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
