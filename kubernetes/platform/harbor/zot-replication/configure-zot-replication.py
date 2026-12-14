#!/usr/bin/env python3
"""Reconcile the Harbor zot-dmz destination registry and event-based push policy idempotently."""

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
    admin_password: str
    zot_registry_name: str
    zot_url: str
    zot_username: str
    zot_password: str
    zot_ca_cert: str
    policy_name: str
    source_filter: str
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
        api_base=require_env("HARBOR_API_BASE").rstrip("/"),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        zot_registry_name=require_env("ZOT_REGISTRY_NAME"),
        zot_url=require_env("ZOT_URL").rstrip("/"),
        zot_username=require_env("ZOT_USERNAME"),
        zot_password=read_secret(require_env("ZOT_PASSWORD_PATH")),
        zot_ca_cert=read_secret(require_env("ZOT_CA_CERT_PATH")),
        policy_name=require_env("REPLICATION_POLICY_NAME"),
        source_filter=require_env("REPLICATION_SOURCE_FILTER"),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


class HarborClient:
    """Minimal stdlib HTTP JSON client for Harbor API v2.0."""

    def __init__(self, base_url: str, admin_password: str) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"admin:{admin_password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"

    def request(self, method: str, path: str, payload: dict | None = None, *, auth: bool = True) -> dict | list | None:
        """Send an HTTP JSON request to Harbor and return decoded JSON if present."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"Accept": "application/json"}
        if auth:
            headers["Authorization"] = self.auth_header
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
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Harbor {method} {path} failed ({exc.code}): {body}") from exc


def wait_for_ready(client: HarborClient, cfg: Config) -> None:
    """Wait until Harbor /api/v2.0/health reports all components healthy."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            health = client.request("GET", "/api/v2.0/health", auth=False)
            if isinstance(health, dict) and health.get("status") == "healthy":
                print(f"Harbor healthy on attempt {attempt}", flush=True)
                return
            last_error = f"health={health}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Harbor did not become healthy after {cfg.ready_attempts} attempts: {last_error}")


def list_registries(client: HarborClient) -> dict[str, dict]:
    """Return all configured Harbor registry endpoints keyed by exact name."""
    items = client.request("GET", "/api/v2.0/registries?page=1&page_size=100") or []
    return {r["name"]: r for r in items if isinstance(r, dict) and r.get("name")}


def ensure_zot_registry(client: HarborClient, cfg: Config) -> int:
    """Idempotently configure the zot-dmz endpoint with per-registry CA trust and return its ID."""
    # Reconcile zot-dmz separately from harbor-bootstrap to avoid a cyclic bootstrap
    # dependency with DMZ workers, since Harbor validates destination reachability on write.
    # Scope internal CA trust to this registry endpoint rather than Harbor's global CA bundle.
    description = "Centralized DMZ OCI artifact registry (zot)"
    registry_type = "docker-registry"
    existing = list_registries(client).get(cfg.zot_registry_name)

    if existing is not None and existing.get("type") != registry_type:
        client.request("DELETE", f"/api/v2.0/registries/{existing['id']}")
        print(
            f"Deleted registry {cfg.zot_registry_name} (type {existing.get('type')} -> {registry_type})",
            flush=True,
        )
        existing = None

    if existing is None:
        client.request(
            "POST",
            "/api/v2.0/registries",
            {
                "name": cfg.zot_registry_name,
                "description": description,
                "type": registry_type,
                "url": cfg.zot_url,
                "credential": {
                    "type": "basic",
                    "access_key": cfg.zot_username,
                    "access_secret": cfg.zot_password,
                },
                "insecure": False,
                "ca_certificate": cfg.zot_ca_cert,
            },
        )
        created = list_registries(client).get(cfg.zot_registry_name)
        if created is None:
            raise RuntimeError(f"Created registry {cfg.zot_registry_name} not found after POST")
        reg_id = int(created["id"])
        print(f"Created registry {cfg.zot_registry_name} (id={reg_id}, url={cfg.zot_url})", flush=True)
        return reg_id

    reg_id = int(existing["id"])
    # Harbor masks stored secrets on read, so always update to keep rotated credentials
    # and CA certificates in sync while re-validating destination health.
    client.request(
        "PUT",
        f"/api/v2.0/registries/{reg_id}",
        {
            "name": cfg.zot_registry_name,
            "description": description,
            "url": cfg.zot_url,
            "credential_type": "basic",
            "access_key": cfg.zot_username,
            "access_secret": cfg.zot_password,
            "insecure": False,
            "ca_certificate": cfg.zot_ca_cert,
        },
    )
    print(f"Synchronized registry {cfg.zot_registry_name} (id={reg_id}, url={cfg.zot_url})", flush=True)
    return reg_id


def _normalize_filters(filters: list | None) -> list[tuple[str, str, str]]:
    """Normalize Harbor replication filter entries for equality comparison."""
    return [
        (str(f.get("type", "")), str(f.get("value", "")), str(f.get("decoration") or ""))
        for f in (filters or [])
        if isinstance(f, dict)
    ]


def _policy_matches(current: dict, desired: dict) -> bool:
    """Return True when the live Harbor replication policy matches desired settings."""
    src_id = (current.get("src_registry") or {}).get("id") or 0
    dst_id = (current.get("dest_registry") or {}).get("id") or 0
    trig = current.get("trigger") or {}
    cron = ((trig.get("trigger_settings") or {}).get("cron")) or ""
    return (
        current.get("name") == desired["name"]
        and (current.get("description") or "") == desired["description"]
        and int(src_id) == 0
        and int(dst_id) == int(desired["dest_registry"]["id"])
        and (current.get("dest_namespace") or "") == desired["dest_namespace"]
        and current.get("dest_namespace_replace_count") == desired["dest_namespace_replace_count"]
        and _normalize_filters(current.get("filters")) == _normalize_filters(desired["filters"])
        and trig.get("type") == desired["trigger"]["type"]
        and cron == ""
        and bool(current.get("deletion")) == desired["deletion"]
        and bool(current.get("replicate_deletion")) == desired["replicate_deletion"]
        and bool(current.get("override")) == desired["override"]
        and bool(current.get("enabled")) == desired["enabled"]
        and int(current.get("speed") or 0) == desired["speed"]
        and bool(current.get("copy_by_chunk")) == desired["copy_by_chunk"]
    )


def ensure_push_policy(client: HarborClient, cfg: Config, dest_registry_id: int) -> None:
    """Idempotently configure the event-based push replication policy for artifacts/**."""
    # Keep deletion replication disabled so untags do not fail against standard OCI registries
    # and promoted artifacts remain available to downstream clusters.
    desired = {
        "name": cfg.policy_name,
        "description": "Push artifacts/** images and OCI artifacts to kube-dmz zot",
        "src_registry": None,
        "dest_registry": {"id": dest_registry_id},
        "dest_namespace": "",
        "dest_namespace_replace_count": -1,
        "filters": [{"type": "name", "value": cfg.source_filter}],
        "trigger": {"type": "event_based", "trigger_settings": {"cron": ""}},
        "deletion": False,
        "replicate_deletion": False,
        "override": True,
        "enabled": True,
        "speed": 0,
        "copy_by_chunk": False,
    }
    policies = client.request("GET", "/api/v2.0/replication/policies?page=1&page_size=100") or []
    existing = next(
        (p for p in policies if isinstance(p, dict) and p.get("name") == cfg.policy_name),
        None,
    )
    if existing is None:
        client.request("POST", "/api/v2.0/replication/policies", desired)
        print(f"Created replication policy {cfg.policy_name}", flush=True)
        return

    policy_id = int(existing["id"])
    if _policy_matches(existing, desired):
        print(f"Replication policy {cfg.policy_name} (id={policy_id}) already up to date", flush=True)
        return

    client.request("PUT", f"/api/v2.0/replication/policies/{policy_id}", desired)
    print(f"Updated replication policy {cfg.policy_name} (id={policy_id})", flush=True)


def main() -> int:
    """Reconcile Harbor zot-dmz endpoint and event-based push replication policy."""
    cfg = load_config()
    client = HarborClient(cfg.api_base, cfg.admin_password)
    wait_for_ready(client, cfg)
    dest_registry_id = ensure_zot_registry(client, cfg)
    ensure_push_policy(client, cfg, dest_registry_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
