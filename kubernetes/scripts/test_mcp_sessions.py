#!/usr/bin/env python3
"""Unit tests for kubernetes/scripts/mcp-sessions.py."""

from __future__ import annotations

import importlib.util
import io
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock
import urllib.parse

SCRIPT_PATH = Path(__file__).resolve().parent / "mcp-sessions.py"
SPEC = importlib.util.spec_from_file_location("mcp_sessions", SCRIPT_PATH)
assert SPEC and SPEC.loader
mcp_sessions = importlib.util.module_from_spec(SPEC)
sys.modules["mcp_sessions"] = mcp_sessions
SPEC.loader.exec_module(mcp_sessions)


def make_token_row(
    pk: int,
    user: str,
    auth_time: int | None,
    expires: str,
    *,
    revoked: bool = False,
    is_expired: bool = False,
    scope: list[str] | None = None,
) -> dict:
    """Build a synthetic Authentik OAuth2 token API record."""
    claims = {"sub": user, "preferred_username": user}
    if auth_time is not None:
        claims["auth_time"] = auth_time
    return {
        "pk": pk,
        "provider": {"pk": 7, "name": "homelab-mcp"},
        "user": {"pk": 10, "username": user},
        "is_expired": is_expired,
        "expires": expires,
        "scope": scope or ["openid", "profile", "email", "groups", "offline_access"],
        "id_token": json.dumps(claims, indent=4),
        "revoked": revoked,
    }


class FakeAuthentikApiHandler(BaseHTTPRequestHandler):
    """In-memory stub for Authentik /api/v3/ OAuth2 provider & token endpoints."""

    expected_token = "super-secret-api-token"
    providers: list[dict] = []
    refresh_tokens: list[dict] = []
    access_tokens: list[dict] = []
    operations: list[tuple[str, str]] = []

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, payload: object | None = None) -> None:
        raw = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def _authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {self.expected_token}"

    def _paginate(self, rows: list[dict], page: int, page_size: int = 1) -> dict:
        start = (page - 1) * page_size
        chunk = rows[start : start + page_size]
        next_page = page + 1 if start + page_size < len(rows) else 0
        return {"pagination": {"next": next_page, "current": page}, "results": chunk}

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(403, {"detail": "forbidden"})
            return
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        page = int(qs.get("page", ["1"])[0])
        if parsed.path == "/api/v3/providers/oauth2/":
            self._send(200, self._paginate(self.providers, page, page_size=10))
            return
        if parsed.path == "/api/v3/oauth2/refresh_tokens/":
            self._send(200, self._paginate(self.refresh_tokens, page, page_size=2))
            return
        if parsed.path == "/api/v3/oauth2/access_tokens/":
            self._send(200, self._paginate(self.access_tokens, page, page_size=2))
            return
        self._send(404, {"detail": "not found"})

    def do_DELETE(self) -> None:
        if not self._authorized():
            self._send(403, {"detail": "forbidden"})
            return
        self.operations.append(("DELETE", self.path))
        if self.path.startswith("/api/v3/oauth2/refresh_tokens/"):
            pk = int(self.path.rstrip("/").rsplit("/", 1)[-1])
            FakeAuthentikApiHandler.refresh_tokens = [
                r for r in self.refresh_tokens if r["pk"] != pk
            ]
            self._send(204, None)
            return
        if self.path.startswith("/api/v3/oauth2/access_tokens/"):
            pk = int(self.path.rstrip("/").rsplit("/", 1)[-1])
            FakeAuthentikApiHandler.access_tokens = [
                a for a in self.access_tokens if a["pk"] != pk
            ]
            self._send(204, None)
            return
        self._send(404, {"detail": "not found"})


class McpSessionsTest(unittest.TestCase):
    """Tests for session aggregation, pagination, revocation ordering, and secret hygiene."""

    def setUp(self) -> None:
        FakeAuthentikApiHandler.providers = [
            {"pk": 3, "name": "grafana", "client_id": "grafana"},
            {"pk": 7, "name": "homelab-mcp", "client_id": "homelab-mcp"},
        ]
        FakeAuthentikApiHandler.refresh_tokens = [
            make_token_row(11, "jackie", 1700000100, "2026-12-28T10:00:00Z", revoked=True),
            make_token_row(12, "jackie", 1700000100, "2026-12-28T12:00:00Z", revoked=False),
            make_token_row(13, "alice", 1700000200, "2026-12-28T13:00:00Z", revoked=False),
            make_token_row(14, "alice", 1700000000, "2026-12-26T10:00:00Z", is_expired=True),
        ]
        FakeAuthentikApiHandler.access_tokens = [
            make_token_row(101, "jackie", 1700000100, "2026-12-27T12:15:00Z"),
            make_token_row(102, "jackie", 1700000100, "2026-12-27T12:30:00Z"),
            make_token_row(103, "alice", 1700000200, "2026-12-27T13:15:00Z"),
        ]
        FakeAuthentikApiHandler.operations = []
        self.srv = HTTPServer(("127.0.0.1", 0), FakeAuthentikApiHandler)
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.dict(
            os.environ,
            {"AUTHENTIK_API_TOKEN": FakeAuthentikApiHandler.expected_token},
            clear=False,
        ), mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            code = mcp_sessions.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_sessions_pagination_grouping_and_filters(self) -> None:
        code, stdout, stderr = self._run_cli(
            ["sessions", "--url", self.base_url, "--ca-file", "", "--json"]
        )
        self.assertEqual(code, 0, stderr)
        doc = json.loads(stdout)
        self.assertEqual(doc["provider_pk"], 7)
        sessions = doc["sessions"]
        # Expired session 1700000000 is hidden, and rotated refresh pk=11 is excluded.
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["user"], "alice")
        self.assertEqual(sessions[0]["refresh_pks"], [13])
        self.assertEqual(sessions[0]["access_pks"], [103])
        self.assertEqual(sessions[1]["user"], "jackie")
        self.assertEqual(sessions[1]["refresh_pks"], [12])
        self.assertEqual(sessions[1]["access_pks"], [101, 102])
        self.assertEqual(sessions[1]["access_expires"], "2026-12-27T12:30:00Z")

        # --include-revoked surfaces rotated pk=11 and expired session pk=14.
        code, stdout, _ = self._run_cli(
            ["sessions", "--url", self.base_url, "--ca-file", "", "--include-revoked", "--json"]
        )
        self.assertEqual(code, 0)
        all_sessions = json.loads(stdout)["sessions"]
        self.assertEqual(len(all_sessions), 3)
        jackie_sess = next(s for s in all_sessions if s["session"] == "1700000100")
        self.assertEqual(jackie_sess["refresh_pks"], [11, 12])

    def test_revoke_by_id_deletes_refresh_before_access(self) -> None:
        code, stdout, stderr = self._run_cli(
            ["revoke", "--url", self.base_url, "--ca-file", "", "--id", "12", "--json"]
        )
        self.assertEqual(code, 0, stderr)
        doc = json.loads(stdout)
        self.assertEqual(doc["refresh_tokens_deleted"], [11, 12])
        self.assertEqual(doc["access_tokens_deleted"], [101, 102])
        self.assertEqual(
            FakeAuthentikApiHandler.operations,
            [
                ("DELETE", "/api/v3/oauth2/refresh_tokens/11/"),
                ("DELETE", "/api/v3/oauth2/refresh_tokens/12/"),
                ("DELETE", "/api/v3/oauth2/access_tokens/101/"),
                ("DELETE", "/api/v3/oauth2/access_tokens/102/"),
            ],
        )
        # Alice's session remains untouched.
        self.assertEqual([r["pk"] for r in FakeAuthentikApiHandler.refresh_tokens], [13, 14])
        self.assertEqual([a["pk"] for a in FakeAuthentikApiHandler.access_tokens], [103])

    def test_revoke_selectors_dry_run_and_secret_scrubbing(self) -> None:
        code, stdout, stderr = self._run_cli(
            ["revoke", "--url", self.base_url, "--ca-file", "", "--user", "alice", "--dry-run", "--json"]
        )
        self.assertEqual(code, 0, stderr)
        doc = json.loads(stdout)
        self.assertTrue(doc["dry_run"])
        self.assertEqual(doc["refresh_tokens_deleted"], [13, 14])
        self.assertEqual(doc["access_tokens_deleted"], [103])
        self.assertEqual(FakeAuthentikApiHandler.operations, [])

        # --session
        code, stdout, _ = self._run_cli(
            ["revoke", "--url", self.base_url, "--ca-file", "", "--session", "1700000200", "--json"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["refresh_tokens_deleted"], [13])

        # --all
        code, stdout, _ = self._run_cli(
            ["revoke", "--url", self.base_url, "--ca-file", "", "--all", "--json"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(FakeAuthentikApiHandler.refresh_tokens, [])
        self.assertEqual(FakeAuthentikApiHandler.access_tokens, [])

        # Secret token must be redacted from error messages.
        scrubbed = mcp_sessions._sanitize_error(
            f"failed with token {FakeAuthentikApiHandler.expected_token}",
            (FakeAuthentikApiHandler.expected_token,),
        )
        self.assertNotIn(FakeAuthentikApiHandler.expected_token, scrubbed)
        self.assertIn("[REDACTED]", scrubbed)


if __name__ == "__main__":
    unittest.main()
