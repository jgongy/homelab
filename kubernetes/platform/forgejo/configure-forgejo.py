#!/usr/bin/env python3
"""Bootstrap Forgejo public mirror organization and GitHub pull-mirror repository idempotently."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from ConfigMap env vars and mounted Secret files."""

    api_base: str
    admin_username: str
    admin_password: str
    org_name: str
    repo_name: str
    clone_addr: str
    mirror_interval: str
    ready_attempts: int
    ready_interval_seconds: int


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def read_secret(path: str) -> str:
    """Read a trimmed secret value from a mounted file."""
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"Secret file is empty: {path}")
    return value


def load_config() -> Config:
    """Load runtime configuration from ConfigMap and Secret mounts."""
    return Config(
        api_base=require_env("FORGEJO_API_BASE").rstrip("/"),
        admin_username=read_secret(require_env("ADMIN_USERNAME_PATH")),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        org_name=require_env("ORG_NAME"),
        repo_name=require_env("REPO_NAME"),
        clone_addr=require_env("CLONE_ADDR"),
        mirror_interval=require_env("MIRROR_INTERVAL"),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


class ForgejoClient:
    """Minimal stdlib HTTP JSON client for Forgejo REST API v1."""

    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        allow_404: bool = False,
    ) -> dict | list | None:
        """Send an HTTP JSON request to Forgejo and return decoded JSON or None on 204/404."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            "Authorization": self.auth_header,
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return None
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Forgejo {method} {path} failed ({exc.code}): {body}") from exc


def wait_for_ready(client: ForgejoClient, cfg: Config) -> None:
    """Poll Forgejo until HTTP API responds cleanly with admin authentication."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            ver = client.request("GET", "/api/v1/version")
            user = client.request("GET", "/api/v1/user")
            if isinstance(ver, dict) and isinstance(user, dict) and user.get("username"):
                print(f"Forgejo healthy (version={ver.get('version')}) on attempt {attempt}", flush=True)
                return
            last_error = f"unexpected response: {ver}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Forgejo did not become ready after {cfg.ready_attempts} attempts: {last_error}")


def ensure_org(client: ForgejoClient, org_name: str) -> None:
    """Ensure the public organization exists."""
    existing = client.request("GET", f"/api/v1/orgs/{org_name}", allow_404=True)
    if existing is not None:
        print(f"Organization {org_name} already exists", flush=True)
        return

    client.request("POST", "/api/v1/orgs", {"username": org_name, "visibility": "public"})
    print(f"Created public organization {org_name}", flush=True)


def ensure_mirror_repo(client: ForgejoClient, cfg: Config) -> None:
    """Ensure the pull-mirror repository exists and trigger a mirror sync."""
    repo_path = f"/api/v1/repos/{cfg.org_name}/{cfg.repo_name}"
    existing = client.request("GET", repo_path, allow_404=True)
    if existing is None:
        client.request(
            "POST",
            "/api/v1/repos/migrate",
            {
                "clone_addr": cfg.clone_addr,
                "mirror": True,
                "mirror_interval": cfg.mirror_interval,
                "private": False,
                "repo_owner": cfg.org_name,
                "repo_name": cfg.repo_name,
                "service": "git",
            },
        )
        print(f"Created pull mirror {cfg.org_name}/{cfg.repo_name} -> {cfg.clone_addr}", flush=True)
        return

    if not isinstance(existing, dict) or not existing.get("mirror"):
        raise RuntimeError(f"Repository {cfg.org_name}/{cfg.repo_name} exists but is not a mirror")

    if existing.get("mirror_interval") != cfg.mirror_interval:
        client.request("PATCH", repo_path, {"mirror_interval": cfg.mirror_interval})
        print(f"Updated mirror_interval on {cfg.org_name}/{cfg.repo_name} to {cfg.mirror_interval}", flush=True)

    client.request("POST", f"{repo_path}/mirror-sync")
    print(f"Triggered mirror sync on {cfg.org_name}/{cfg.repo_name}", flush=True)


def main() -> int:
    """Run Forgejo bootstrap reconciliation."""
    cfg = load_config()
    client = ForgejoClient(cfg.api_base, cfg.admin_username, cfg.admin_password)
    wait_for_ready(client, cfg)
    ensure_org(client, cfg.org_name)
    ensure_mirror_repo(client, cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
