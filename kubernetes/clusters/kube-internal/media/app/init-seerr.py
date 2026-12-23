#!/usr/bin/env python3
"""Initialize Seerr config directory and declaratively sync OIDC settings."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any

CONFIG_DIR = Path("/app/config")
DOCKER_MARKER = CONFIG_DIR / "DOCKER"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
INTERNAL_SECRET_PATH = Path("/run/secrets/seerr-oidc/client_secret")
PUBLIC_SECRET_PATH = Path("/run/secrets/seerr-oidc/public_client_secret")
PUBLIC_OIDC_PROVIDER_SLUG = "authentik-public"
INTERNAL_OIDC_PROVIDER_SLUG = "authentik"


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

    atomic_write_text(SETTINGS_PATH, json.dumps(data, indent=1) + "\n", mode=0o600)
    print(
        "Configured Seerr OIDC providers "
        f"'{PUBLIC_OIDC_PROVIDER_SLUG}' and '{INTERNAL_OIDC_PROVIDER_SLUG}' in {SETTINGS_PATH}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
