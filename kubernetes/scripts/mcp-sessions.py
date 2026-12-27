#!/usr/bin/env python3
"""Inspect and centrally revoke homelab-mcp OAuth sessions and tokens in Authentik."""

from __future__ import annotations

import argparse
import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTHENTIK_URL = "https://authentik.platform.kube.internal.jackie.gg"
DEFAULT_PROVIDER_NAME = "homelab-mcp"
DEFAULT_SECRET_NAMESPACE = "authentik"
DEFAULT_SECRET_NAME = "authentik-mcp-revoker-token"
DEFAULT_SECRET_KEY = "token"
DEFAULT_CA_FILE = REPO_ROOT / "ca-cert" / "root" / "ca.crt"


def _sanitize_error(message: str, secrets: tuple[str, ...] = ()) -> str:
    """Scrub secret values before including an exception message in output."""
    sanitized = message
    for secret in secrets:
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def build_ssl_context(ca_file: str | Path | None) -> ssl.SSLContext:
    """Build an SSL context trusting the homelab root CA when configured."""
    if ca_file is None or str(ca_file).strip() == "":
        return ssl.create_default_context()
    path = Path(ca_file)
    if not path.is_file():
        raise RuntimeError(f"CA certificate not found: {path}")
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(cafile=str(path))
    return ctx


def fetch_secret_token(namespace: str, secret_name: str, secret_key: str) -> str:
    """Read and base64-decode a secret token via kubectl without printing secret material."""
    cmd = [
        "kubectl",
        "-n",
        namespace,
        "get",
        "secret",
        secret_name,
        "-o",
        f"jsonpath={{.data.{secret_key}}}",
    ]
    result = subprocess.run(cmd, text=True, capture_output=True)
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        raise RuntimeError(
            f"kubectl failed reading {namespace}/{secret_name} (exit {result.returncode}): {err}"
        )
    encoded = result.stdout.strip()
    if not encoded:
        raise RuntimeError(
            f"Secret {namespace}/{secret_name} has an empty or missing key {secret_key!r}."
        )
    try:
        token = base64.b64decode(encoded, validate=True).decode("utf-8").rstrip("\r\n")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise RuntimeError(
            f"Failed to base64-decode key {secret_key!r} from {namespace}/{secret_name}."
        ) from exc
    if not token:
        raise RuntimeError(
            f"Decoded key {secret_key!r} in {namespace}/{secret_name} is empty."
        )
    return token


def resolve_api_token(namespace: str, secret_name: str, secret_key: str) -> str:
    """Resolve Authentik API token from AUTHENTIK_API_TOKEN or kube-platform Secret."""
    env_token = os.environ.get("AUTHENTIK_API_TOKEN", "").strip()
    if env_token:
        return env_token
    return fetch_secret_token(namespace, secret_name, secret_key)


class AuthentikClient:
    """Minimal Authentik REST API v3 client using Python stdlib urllib."""

    def __init__(
        self,
        base_url: str,
        token: str,
        ssl_context: ssl.SSLContext | None = None,
        timeout: int = 15,
    ) -> None:
        parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Invalid Authentik base URL: {base_url!r}")
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.ssl_context = ssl_context
        self.timeout = timeout

    def request_json(
        self,
        method: str,
        path: str,
        query: dict[str, Any] | None = None,
    ) -> Any:
        """Perform an authenticated JSON request to Authentik and return decoded JSON (or None)."""
        qs = f"?{urllib.parse.urlencode(query)}" if query else ""
        url = f"{self.base_url}{path}{qs}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
            },
            method=method,
        )
        secrets = (self._token,)
        try:
            with urllib.request.urlopen(req, context=self.ssl_context, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8").strip()
                if not raw:
                    return None
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").strip()
            detail = _sanitize_error(body[:200], secrets)
            raise RuntimeError(
                f"Authentik API {method} {path} failed with HTTP {exc.code}: {detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RuntimeError(
                f"Authentik API {method} {path} failed: {_sanitize_error(str(exc), secrets)}"
            ) from exc

    def list_paginated(self, path: str, query: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Fetch all pages of a DRF/Authentik paginated endpoint."""
        items: list[dict[str, Any]] = []
        page = 1
        seen_pages: set[int] = set()
        while True:
            if page in seen_pages or page > 1000:
                raise RuntimeError(f"Pagination loop detected on {path} at page={page}.")
            seen_pages.add(page)
            merged_query = dict(query or {})
            merged_query["page"] = page
            merged_query.setdefault("page_size", 100)
            payload = self.request_json("GET", path, query=merged_query)
            if not isinstance(payload, dict):
                raise RuntimeError(f"Unexpected non-object pagination response from {path}.")
            results = payload.get("results") or []
            if not isinstance(results, list):
                raise RuntimeError(f"Unexpected results type from {path}.")
            items.extend(r for r in results if isinstance(r, dict))
            pagination = payload.get("pagination") or {}
            next_page = pagination.get("next") if isinstance(pagination, dict) else None
            if not isinstance(next_page, int) or next_page <= 0:
                break
            page = next_page
        return items

    def find_provider_pk(self, provider_name: str) -> int:
        """Resolve an OAuth2Provider primary key by exact name or client_id."""
        providers = self.list_paginated("/api/v3/providers/oauth2/", {"search": provider_name})
        for item in providers:
            if item.get("name") == provider_name or item.get("client_id") == provider_name:
                pk = item.get("pk")
                if isinstance(pk, int):
                    return pk
        raise RuntimeError(f"OAuth2 provider {provider_name!r} was not found in Authentik.")

    def list_tokens(self, provider_pk: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (refresh_tokens, access_tokens) for provider_pk."""
        refresh = self.list_paginated("/api/v3/oauth2/refresh_tokens/", {"provider": provider_pk})
        access = self.list_paginated("/api/v3/oauth2/access_tokens/", {"provider": provider_pk})
        return refresh, access

    def delete_refresh_token(self, pk: int) -> None:
        """Delete a RefreshToken row via Authentik REST API."""
        self.request_json("DELETE", f"/api/v3/oauth2/refresh_tokens/{pk}/")

    def delete_access_token(self, pk: int) -> None:
        """Delete an AccessToken row via Authentik REST API."""
        self.request_json("DELETE", f"/api/v3/oauth2/access_tokens/{pk}/")


def parse_id_token(raw: Any) -> dict[str, Any]:
    """Decode Authentik TokenModelSerializer's JSON-encoded id_token string safely."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


@dataclass(frozen=True)
class TokenMeta:
    """Normalized metadata extracted from an Authentik RefreshToken or AccessToken API record."""

    kind: str
    pk: int
    user: str
    auth_time: int | None
    expires: str
    is_expired: bool
    revoked: bool
    scopes: tuple[str, ...]


def extract_token_meta(raw: dict[str, Any], kind: str) -> TokenMeta:
    """Normalize an Authentik token JSON record into TokenMeta."""
    pk = int(raw["pk"])
    id_claims = parse_id_token(raw.get("id_token"))
    user_obj = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    username = str(
        user_obj.get("username")
        or id_claims.get("preferred_username")
        or id_claims.get("email")
        or id_claims.get("sub")
        or "unknown"
    )
    raw_auth_time = id_claims.get("auth_time")
    auth_time = (
        int(raw_auth_time)
        if isinstance(raw_auth_time, (int, float)) and not isinstance(raw_auth_time, bool)
        else None
    )
    scopes_raw = raw.get("scope") or []
    scopes = tuple(str(s) for s in scopes_raw if s) if isinstance(scopes_raw, list) else ()
    return TokenMeta(
        kind=kind,
        pk=pk,
        user=username,
        auth_time=auth_time,
        expires=str(raw.get("expires") or "-"),
        is_expired=bool(raw.get("is_expired")),
        revoked=bool(raw.get("revoked")),
        scopes=scopes,
    )


def _format_utc(ts: int | None) -> str:
    if ts is None:
        return "-"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def _parse_iso_ts(value: str) -> float:
    if not value or value == "-":
        return -1.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return -1.0


def _max_expiry(values: list[str]) -> str:
    if not values:
        return "-"
    return max(values, key=lambda v: (_parse_iso_ts(v), v))


def build_sessions(
    refresh_tokens: list[dict[str, Any]],
    access_tokens: list[dict[str, Any]],
    *,
    user_filter: str | None = None,
    include_revoked: bool = False,
) -> list[dict[str, Any]]:
    """Group homelab-mcp refresh and access tokens into logical login sessions."""
    grouped: dict[tuple[str, tuple[str, Any]], dict[str, Any]] = {}

    for kind, records in (("refresh", refresh_tokens), ("access", access_tokens)):
        for raw in records:
            meta = extract_token_meta(raw, kind)
            if user_filter and meta.user != user_filter:
                continue
            if not include_revoked and (meta.revoked or meta.is_expired):
                continue

            key_part: tuple[str, Any] = (
                ("auth_time", meta.auth_time)
                if meta.auth_time is not None
                else ("untracked", meta.kind, meta.pk)
            )
            group_key = (meta.user, key_part)
            entry = grouped.get(group_key)
            if entry is None:
                entry = {
                    "session": str(meta.auth_time) if meta.auth_time is not None else f"{meta.kind}-{meta.pk}",
                    "user": meta.user,
                    "auth_time": meta.auth_time,
                    "logged_in_utc": _format_utc(meta.auth_time),
                    "refresh_pks": [],
                    "access_pks": [],
                    "_refresh_exp": [],
                    "_access_exp": [],
                    "scopes": set(),
                    "_all_inactive": True,
                }
                grouped[group_key] = entry

            if kind == "refresh":
                entry["refresh_pks"].append(meta.pk)
                entry["_refresh_exp"].append(meta.expires)
            else:
                entry["access_pks"].append(meta.pk)
                entry["_access_exp"].append(meta.expires)
            entry["scopes"].update(meta.scopes)
            if not meta.revoked and not meta.is_expired:
                entry["_all_inactive"] = False

    sessions: list[dict[str, Any]] = []
    for entry in grouped.values():
        sessions.append(
            {
                "session": entry["session"],
                "user": entry["user"],
                "auth_time": entry["auth_time"],
                "logged_in_utc": entry["logged_in_utc"],
                "refresh_pks": sorted(entry["refresh_pks"]),
                "access_pks": sorted(entry["access_pks"]),
                "refresh_expires": _max_expiry(entry["_refresh_exp"]),
                "access_expires": _max_expiry(entry["_access_exp"]),
                "scopes": sorted(entry["scopes"]),
                "inactive": entry["_all_inactive"],
            }
        )

    sessions.sort(key=lambda s: (-(s["auth_time"] or 0), s["user"], s["session"]))
    return sessions


def select_tokens_for_revocation(
    refresh_tokens: list[dict[str, Any]],
    access_tokens: list[dict[str, Any]],
    *,
    token_id: int | None = None,
    session_auth_time: int | None = None,
    user: str | None = None,
    revoke_all: bool = False,
) -> tuple[list[int], list[int]]:
    """Select (refresh_pks, access_pks) to delete for central revocation."""
    modes = int(token_id is not None) + int(session_auth_time is not None) + int(
        user is not None and session_auth_time is None
    ) + int(revoke_all)
    if modes != 1:
        raise ValueError("Specify exactly one selector: --id, --session [--user], --user, or --all.")
    if user is not None and (token_id is not None or revoke_all):
        raise ValueError("--user cannot be combined with --id or --all.")

    refresh_meta = [extract_token_meta(r, "refresh") for r in refresh_tokens]
    access_meta = [extract_token_meta(a, "access") for a in access_tokens]

    if revoke_all:
        return (
            sorted({m.pk for m in refresh_meta}),
            sorted({m.pk for m in access_meta}),
        )

    if session_auth_time is not None:
        return (
            sorted({m.pk for m in refresh_meta if m.auth_time == session_auth_time and (not user or m.user == user)}),
            sorted({m.pk for m in access_meta if m.auth_time == session_auth_time and (not user or m.user == user)}),
        )

    if user is not None:
        return (
            sorted({m.pk for m in refresh_meta if m.user == user}),
            sorted({m.pk for m in access_meta if m.user == user}),
        )

    # --id: match by RefreshToken PK first, falling back to AccessToken PK.
    anchor = next((m for m in refresh_meta if m.pk == token_id), None)
    if anchor is None:
        anchor = next((m for m in access_meta if m.pk == token_id), None)
    if anchor is None:
        raise RuntimeError(f"Token pk={token_id} was not found for this provider.")

    if anchor.auth_time is not None:
        return (
            sorted({m.pk for m in refresh_meta if m.user == anchor.user and m.auth_time == anchor.auth_time}),
            sorted({m.pk for m in access_meta if m.user == anchor.user and m.auth_time == anchor.auth_time}),
        )
    if anchor.kind == "refresh":
        return ([anchor.pk], [])
    return ([], [anchor.pk])


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    for row in rows:
        print(fmt.format(*row))


def cmd_sessions(client: AuthentikClient, args: argparse.Namespace) -> int:
    """List active homelab-mcp sessions."""
    provider_pk = client.find_provider_pk(args.provider)
    refresh_tokens, access_tokens = client.list_tokens(provider_pk)
    sessions = build_sessions(
        refresh_tokens,
        access_tokens,
        user_filter=args.user,
        include_revoked=args.include_revoked,
    )
    if args.json:
        print(json.dumps({"provider": args.provider, "provider_pk": provider_pk, "sessions": sessions}, indent=2))
        return 0

    if not sessions:
        print(f"No active OAuth sessions found for provider {args.provider!r}.")
        return 0

    headers = ["SESSION", "USER", "LOGGED IN (UTC)", "REFRESH EXPIRES", "ACCESS EXPIRES", "REFRESH PK", "ACCESS PKS", "SCOPES"]
    if args.include_revoked:
        headers.append("STATUS")
    rows: list[list[str]] = []
    for s in sessions:
        row = [
            s["session"],
            s["user"],
            s["logged_in_utc"],
            s["refresh_expires"],
            s["access_expires"],
            ",".join(str(x) for x in s["refresh_pks"]) or "-",
            ",".join(str(x) for x in s["access_pks"]) or "-",
            " ".join(s["scopes"]) or "-",
        ]
        if args.include_revoked:
            row.append("inactive" if s["inactive"] else "active")
        rows.append(row)
    _print_table(headers, rows)
    return 0


def cmd_revoke(client: AuthentikClient, args: argparse.Namespace) -> int:
    """Revoke matching refresh tokens first, then access tokens."""
    provider_pk = client.find_provider_pk(args.provider)
    refresh_tokens, access_tokens = client.list_tokens(provider_pk)
    refresh_pks, access_pks = select_tokens_for_revocation(
        refresh_tokens,
        access_tokens,
        token_id=args.id,
        session_auth_time=args.session,
        user=args.user,
        revoke_all=args.all,
    )

    if not args.dry_run:
        # Delete refresh tokens before access tokens so a client cannot race and mint replacements.
        for pk in refresh_pks:
            client.delete_refresh_token(pk)
        for pk in access_pks:
            client.delete_access_token(pk)

    summary = {
        "provider": args.provider,
        "provider_pk": provider_pk,
        "dry_run": bool(args.dry_run),
        "refresh_tokens_deleted": refresh_pks,
        "access_tokens_deleted": access_pks,
    }
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    if not refresh_pks and not access_pks:
        print(f"No matching tokens found for provider {args.provider!r}.")
        return 0

    verb = "Would revoke" if args.dry_run else "Revoked"
    print(
        f"{verb} {len(refresh_pks)} refresh token(s) {refresh_pks} and "
        f"{len(access_pks)} access token(s) {access_pks} for {args.provider!r}."
    )
    if not args.dry_run:
        print("Active bearer tokens will be rejected by homelab-mcp once its userinfo cache expires (<=10s).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for sessions and revoke subcommands."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default=os.environ.get("AUTHENTIK_URL", DEFAULT_AUTHENTIK_URL), help="Authentik base URL")
    common.add_argument("--provider", default=DEFAULT_PROVIDER_NAME, help="OAuth2 provider name or client_id")
    common.add_argument(
        "--ca-file",
        default=os.environ.get("HOMELAB_CA_FILE", str(DEFAULT_CA_FILE)),
        help="Path to CA bundle (empty string uses system CAs)",
    )
    common.add_argument("--namespace", default=DEFAULT_SECRET_NAMESPACE, help="Kubernetes namespace of revoker Secret")
    common.add_argument("--secret-name", default=DEFAULT_SECRET_NAME, help="Kubernetes Secret holding API token")
    common.add_argument("--secret-key", default=DEFAULT_SECRET_KEY, help="Key inside the revoker Secret")

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sess = sub.add_parser("sessions", parents=[common], help="List homelab-mcp OAuth sessions")
    p_sess.add_argument("--user", help="Filter sessions by Authentik username")
    p_sess.add_argument("--include-revoked", action="store_true", help="Include rotated/revoked/expired rows")
    p_sess.add_argument("--json", action="store_true", help="Emit JSON output")

    p_rev = sub.add_parser("revoke", parents=[common], help="Revoke homelab-mcp OAuth refresh and access tokens")
    p_rev.add_argument("--id", type=int, help="Refresh (or Access) token PK to revoke along with its login session")
    p_rev.add_argument("--session", type=int, help="Session auth_time epoch to revoke")
    p_rev.add_argument("--user", help="Revoke all sessions for username (or disambiguate --session)")
    p_rev.add_argument("--all", action="store_true", help="Revoke all tokens for the homelab-mcp provider")
    p_rev.add_argument("--dry-run", action="store_true", help="Preview matching token PKs without deleting")
    p_rev.add_argument("--json", action="store_true", help="Emit JSON output")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        token = resolve_api_token(args.namespace, args.secret_name, args.secret_key)
        ssl_ctx = build_ssl_context(args.ca_file)
        client = AuthentikClient(args.url, token, ssl_context=ssl_ctx)
        if args.command == "sessions":
            return cmd_sessions(client, args)
        return cmd_revoke(client, args)
    except (RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
