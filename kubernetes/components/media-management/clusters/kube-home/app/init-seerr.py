#!/usr/bin/env python3
"""Initialize Seerr config directory and declaratively sync OIDC and ntfy settings."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from typing import Any
import urllib.error
import urllib.request

CONFIG_DIR = Path("/app/config")
DOCKER_MARKER = CONFIG_DIR / "DOCKER"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
DB_PATH = CONFIG_DIR / "db" / "db.sqlite3"
INTERNAL_SECRET_PATH = Path("/run/secrets/seerr-oidc/client_secret")
PUBLIC_SECRET_PATH = Path("/run/secrets/seerr-oidc/public_client_secret")
NTFY_TOKEN_PATH = Path("/run/secrets/seerr-ntfy/token")
PUBLIC_OIDC_PROVIDER_SLUG = "authentik-public"
INTERNAL_OIDC_PROVIDER_SLUG = "authentik"

# Seerr Notification bitmask (server/lib/notifications/index.ts):
# request lifecycle + failures + reported issues (Created/Comment/Reopened).
NOTIFICATION_MEDIA_PENDING = 2
NOTIFICATION_MEDIA_APPROVED = 4
NOTIFICATION_MEDIA_AVAILABLE = 8
NOTIFICATION_MEDIA_FAILED = 16
NOTIFICATION_MEDIA_DECLINED = 64
NOTIFICATION_MEDIA_AUTO_APPROVED = 128
NOTIFICATION_ISSUE_CREATED = 256
NOTIFICATION_ISSUE_COMMENT = 512
NOTIFICATION_ISSUE_REOPENED = 2048
NTFY_NOTIFICATION_TYPES = (
    NOTIFICATION_MEDIA_PENDING
    | NOTIFICATION_MEDIA_APPROVED
    | NOTIFICATION_MEDIA_AVAILABLE
    | NOTIFICATION_MEDIA_FAILED
    | NOTIFICATION_MEDIA_DECLINED
    | NOTIFICATION_MEDIA_AUTO_APPROVED
    | NOTIFICATION_ISSUE_CREATED
    | NOTIFICATION_ISSUE_COMMENT
    | NOTIFICATION_ISSUE_REOPENED
)


def atomic_write_text(path: Path, content: str, mode: int = 0o600) -> None:
    """Atomically write text to a file with explicit permissions and fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def ensure_dict(mapping: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a mutable nested dict at mapping[key], initializing if absent."""
    val = mapping.get(key)
    if val is None:
        val = {}
        mapping[key] = val
    elif not isinstance(val, dict):
        raise RuntimeError(f"Expected JSON object at settings.{key}, got {type(val).__name__}")
    return val


def load_settings(path: Path) -> dict[str, Any]:
    """Load existing Seerr settings.json or return an empty dict if uninitialized."""
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Expected JSON object in {path}, got {type(parsed).__name__}")
    return parsed


def upsert_providers(
    providers: list[Any], managed: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Place managed OIDC providers first in order while preserving custom providers."""
    managed_slugs = {entry["slug"] for entry in managed}
    preserved = [
        item
        for item in providers
        if isinstance(item, dict) and item.get("slug") not in managed_slugs
    ]
    return [*managed, *preserved]


def read_secret(path: Path, label: str) -> str:
    """Read a required non-empty secret file."""
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"Empty {label} at {path}")
    return value


def configure_ntfy(data: dict[str, Any]) -> str:
    """Declaratively sync Seerr's native ntfy notification agent configuration."""
    ntfy_url = require_env("SEERR_NTFY_URL")
    ntfy_topic = require_env("SEERR_NTFY_TOPIC")
    ntfy_tags = os.environ.get("SEERR_NTFY_TAGS", "").strip()
    priority_raw = os.environ.get("SEERR_NTFY_PRIORITY", "3").strip()
    try:
        ntfy_priority = int(priority_raw)
    except ValueError as exc:
        raise RuntimeError(f"Invalid SEERR_NTFY_PRIORITY: {priority_raw!r}") from exc
    if not 1 <= ntfy_priority <= 5:
        raise RuntimeError(f"SEERR_NTFY_PRIORITY must be between 1 and 5, got {ntfy_priority}")

    ntfy_token = read_secret(NTFY_TOKEN_PATH, "ntfy publisher token")
    if not ntfy_token.startswith("tk_"):
        raise RuntimeError("Invalid ntfy publisher token format (expected 'tk_' prefix)")

    notifications_cfg = ensure_dict(data, "notifications")
    agents_cfg = ensure_dict(notifications_cfg, "agents")
    existing_ntfy = ensure_dict(agents_cfg, "ntfy")
    existing_opts = existing_ntfy.get("options")
    locale = (
        str(existing_opts.get("locale")).strip()
        if isinstance(existing_opts, dict) and existing_opts.get("locale")
        else "en"
    )

    agents_cfg["ntfy"] = {
        "enabled": True,
        "embedPoster": True,
        "types": NTFY_NOTIFICATION_TYPES,
        "options": {
            "url": ntfy_url,
            "topic": ntfy_topic,
            "tags": ntfy_tags,
            "authMethodUsernamePassword": False,
            "username": "",
            "password": "",
            "authMethodToken": True,
            "token": ntfy_token,
            "priority": ntfy_priority,
            "locale": locale,
        },
    }
    return ntfy_topic


def reconcile_jellyfin_user_ids(settings: dict[str, Any]) -> None:
    """Repair stale Jellyfin user IDs in Seerr's SQLite DB before startup."""
    if not DB_PATH.is_file():
        return

    jf = settings.get("jellyfin")
    if not isinstance(jf, dict):
        return

    ip = str(jf.get("ip") or "").strip()
    api_key = str(jf.get("apiKey") or "").strip()
    if not ip or not api_key:
        return

    try:
        port = int(jf.get("port") or 8096)
    except (TypeError, ValueError):
        port = 8096

    scheme = "https" if jf.get("useSsl") else "http"
    host = f"[{ip}]" if ":" in ip and not ip.startswith("[") else ip
    url_base = str(jf.get("urlBase") or "").strip().strip("/")
    prefix = f"/{url_base}" if url_base else ""
    users_url = f"{scheme}://{host}:{port}{prefix}/Users"

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        users_url,
        headers={
            "Authorization": f'MediaBrowser Token="{api_key}"',
            "Accept": "application/json",
        },
    )
    payload: Any = None
    last_exc: Exception | None = None
    for attempt in range(15):
        try:
            with opener.open(req, timeout=5) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code < 500:
                break
            if attempt < 14:
                time.sleep(4)
        except Exception as exc:
            last_exc = exc
            if attempt < 14:
                time.sleep(4)
    if payload is None:
        print(f"Skipping Jellyfin user ID reconciliation (Jellyfin unavailable: {last_exc}).")
        return

    if not isinstance(payload, list):
        return

    live_ids: set[str] = set()
    by_name: dict[str, str] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        user_id = str(entry.get("Id") or "").strip()
        user_name = str(entry.get("Name") or "").strip()
        if user_id:
            live_ids.add(user_id.lower())
            if user_name:
                by_name[user_name.lower()] = user_id

    if not live_ids:
        return

    conn = sqlite3.connect(str(DB_PATH), timeout=5.0)
    try:
        cols = {row[1] for row in conn.execute('PRAGMA table_info("user")')}
        if "id" not in cols or "jellyfinUserId" not in cols:
            return

        name_cols = [c for c in ("jellyfinUsername", "username") if c in cols]
        if not name_cols:
            return

        select_cols = ", ".join(f'"{c}"' for c in ["id", "jellyfinUserId", *name_cols])
        rows = conn.execute(
            f'SELECT {select_cols} FROM "user" '
            'WHERE "jellyfinUserId" IS NOT NULL AND TRIM("jellyfinUserId") != \'\''
        ).fetchall()

        updated = 0
        for row in rows:
            row_id = row[0]
            current_id = str(row[1] or "").strip()
            if not current_id or current_id.lower() in live_ids:
                continue

            matched_id = None
            matched_name = None
            for candidate in row[2:]:
                cand_str = str(candidate or "").strip()
                if cand_str and cand_str.lower() in by_name:
                    matched_id = by_name[cand_str.lower()]
                    matched_name = cand_str
                    break

            if matched_id and matched_id != current_id:
                conn.execute(
                    'UPDATE "user" SET "jellyfinUserId" = ? WHERE "id" = ?',
                    (matched_id, row_id),
                )
                updated += 1
                print(
                    f"Reconciled stale jellyfinUserId for Seerr user#{row_id} "
                    f"({matched_name}): {current_id} -> {matched_id}."
                )

        if updated:
            conn.commit()
    finally:
        conn.close()


def main() -> int:
    """Prepare /app/config and merge Authentik OIDC settings into settings.json."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DOCKER_MARKER.unlink(missing_ok=True)

    app_url = os.environ.get("SEERR_APPLICATION_URL", "").strip()
    internal_issuer_url = require_env("SEERR_OIDC_ISSUER_URL")
    public_issuer_url = require_env("SEERR_PUBLIC_OIDC_ISSUER_URL")
    for env_name, url in (
        ("SEERR_OIDC_ISSUER_URL", internal_issuer_url),
        ("SEERR_PUBLIC_OIDC_ISSUER_URL", public_issuer_url),
    ):
        if not url.endswith("/"):
            raise RuntimeError(
                f"{env_name} must end with '/' for Authentik openid-client discovery."
            )

    internal_client_secret = read_secret(INTERNAL_SECRET_PATH, "internal OIDC client_secret")
    public_client_secret = read_secret(PUBLIC_SECRET_PATH, "public OIDC public_client_secret")
    jellyfin_external_host = os.environ.get("SEERR_JELLYFIN_EXTERNAL_HOST", "").strip()

    data = load_settings(SETTINGS_PATH)

    main_cfg = ensure_dict(data, "main")
    main_cfg.setdefault("mediaServerType", 4)
    main_cfg["oidcLogin"] = True
    main_cfg["applicationUrl"] = app_url

    network_cfg = ensure_dict(data, "network")
    network_cfg["trustProxy"] = True

    if jellyfin_external_host:
        jellyfin_cfg = ensure_dict(data, "jellyfin")
        jellyfin_cfg["externalHostname"] = jellyfin_external_host

    oidc_cfg = ensure_dict(data, "oidc")
    existing_providers = oidc_cfg.get("providers", [])
    if not isinstance(existing_providers, list):
        raise RuntimeError("Expected list at settings.oidc.providers")

    managed_providers = [
        {
            "slug": PUBLIC_OIDC_PROVIDER_SLUG,
            "name": "Authentik",
            "issuerUrl": public_issuer_url,
            "clientId": "seerr-public",
            "clientSecret": public_client_secret,
            "scopes": "openid profile email",
            "newUserLogin": True,
        },
        {
            "slug": INTERNAL_OIDC_PROVIDER_SLUG,
            "name": "Authentik (Internal)",
            "issuerUrl": internal_issuer_url,
            "clientId": "seerr",
            "clientSecret": internal_client_secret,
            "scopes": "openid profile email",
            "newUserLogin": True,
        },
    ]
    oidc_cfg["providers"] = upsert_providers(existing_providers, managed_providers)
    ntfy_topic = configure_ntfy(data)

    atomic_write_text(SETTINGS_PATH, json.dumps(data, indent=1) + "\n", mode=0o600)
    reconcile_jellyfin_user_ids(data)
    print(
        "Configured Seerr OIDC providers "
        f"'{PUBLIC_OIDC_PROVIDER_SLUG}' and '{INTERNAL_OIDC_PROVIDER_SLUG}' "
        f"and ntfy topic '{ntfy_topic}' in {SETTINGS_PATH}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
