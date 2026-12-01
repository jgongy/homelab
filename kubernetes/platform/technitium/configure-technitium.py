#!/usr/bin/env python3
"""Bootstrap Technitium DNS TSIG key and Primary zone ACLs idempotently."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class Config:
    """Configuration loaded from environment variables and mounted Secret files."""

    api_base: str
    zone: str
    query_access: str
    allowed_record_types: str
    tsig_key_name: str
    tsig_algorithm: str
    tsig_secret: str
    admin_password: str
    update_network_acl: str
    zone_transfer_network_acl: str
    notify_name_servers: str
    ready_attempts: int
    ready_interval_seconds: int


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def read_secret(path: str) -> str:
    """Read a trimmed secret value from a mounted Kubernetes Secret file."""
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"Secret file is empty: {path}")
    return value


def load_config() -> Config:
    """Load runtime configuration from ConfigMap env vars and Secret files."""
    return Config(
        api_base=require_env("TECHNITIUM_API_BASE").rstrip("/"),
        zone=require_env("CLUSTER_DOMAIN"),
        query_access=require_env("QUERY_ACCESS"),
        allowed_record_types=require_env("ALLOWED_RECORD_TYPES"),
        tsig_key_name=require_env("TSIG_KEY_NAME"),
        tsig_algorithm=require_env("TSIG_ALGORITHM"),
        tsig_secret=read_secret(require_env("TSIG_SECRET_PATH")),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        update_network_acl=require_env("UPDATE_NETWORK_ACL"),
        zone_transfer_network_acl=require_env("ZONE_TRANSFER_NETWORK_ACL"),
        notify_name_servers=require_env("NOTIFY_NAME_SERVERS"),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


def api_request(
    base_url: str,
    method: str,
    path: str,
    *,
    params: dict[str, str] | None = None,
    form: dict[str, str] | None = None,
) -> dict:
    """Send an HTTP request to Technitium DNS Admin API and return parsed JSON."""
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    url = f"{base_url}/{path.lstrip('/')}{query}"
    headers = {"Accept": "application/json"}
    data: bytes | None = None
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def require_ok(resp: dict, action: str) -> dict:
    """Verify Technitium API JSON status is ok and return response payload."""
    if resp.get("status") != "ok":
        msg = resp.get("errorMessage") or "unknown error"
        raise RuntimeError(f"Technitium API {action} failed: {msg}")
    return resp


def wait_for_ready(cfg: Config) -> None:
    """Poll Technitium healthCheck endpoint until the HTTP Admin API is ready."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            resp = api_request(cfg.api_base, "GET", "/api/dnsClient/healthCheck")
            if resp.get("status") == "ok":
                print(f"Technitium API ready on attempt {attempt}")
                return
            last_error = f"status={resp.get('status')}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(
        f"Technitium API did not become ready after {cfg.ready_attempts} attempts: {last_error}"
    )


def extract_token(resp: dict) -> str:
    """Extract session token from Technitium login response."""
    return str(resp.get("token") or (resp.get("response") or {}).get("token") or "")


def login_or_rotate_default(cfg: Config) -> str:
    """Authenticate with configured password, rotating default admin/admin if needed."""
    resp = api_request(
        cfg.api_base,
        "POST",
        "/api/user/login",
        form={"user": "admin", "pass": cfg.admin_password},
    )
    if resp.get("status") == "ok" and (token := extract_token(resp)):
        return token

    default_resp = api_request(
        cfg.api_base,
        "POST",
        "/api/user/login",
        form={"user": "admin", "pass": "admin"},
    )
    default_token = extract_token(default_resp)
    if default_resp.get("status") != "ok" or not default_token:
        raise RuntimeError("Failed to authenticate as admin with configured or default password")

    try:
        change_resp = api_request(
            cfg.api_base,
            "POST",
            "/api/user/changePassword",
            form={"token": default_token, "pass": "admin", "newPass": cfg.admin_password},
        )
        require_ok(change_resp, "changePassword")
    finally:
        try:
            api_request(cfg.api_base, "GET", "/api/user/logout", params={"token": default_token})
        except Exception:
            pass

    relogin = api_request(
        cfg.api_base,
        "POST",
        "/api/user/login",
        form={"user": "admin", "pass": cfg.admin_password},
    )
    token = extract_token(require_ok(relogin, "re-login"))
    if not token:
        raise RuntimeError("Re-login succeeded without returning a session token")
    print("Rotated default Technitium admin password")
    return token


def ensure_tsig_key(cfg: Config, token: str) -> None:
    """Idempotently register the ExternalDNS TSIG key without clobbering other TSIG keys."""
    settings_resp = require_ok(
        api_request(cfg.api_base, "GET", "/api/settings/get", params={"token": token}),
        "settings/get",
    )
    existing = list((settings_resp.get("response") or {}).get("tsigKeys") or [])
    desired_entry = {
        "keyName": cfg.tsig_key_name,
        "sharedSecret": cfg.tsig_secret,
        "algorithmName": cfg.tsig_algorithm,
    }

    updated: list[dict[str, str]] = []
    found = False
    changed = False
    for entry in existing:
        if str(entry.get("keyName", "")).lower() == cfg.tsig_key_name.lower():
            found = True
            updated.append(desired_entry)
            if (
                entry.get("keyName") != desired_entry["keyName"]
                or entry.get("sharedSecret") != desired_entry["sharedSecret"]
                or entry.get("algorithmName") != desired_entry["algorithmName"]
            ):
                changed = True
        else:
            updated.append(entry)

    if not found:
        updated.append(desired_entry)
        changed = True

    if not changed:
        print(f"TSIG key {cfg.tsig_key_name} already configured")
        return

    encoded = "|".join(
        f"{item['keyName']}|{item['sharedSecret']}|{item['algorithmName']}" for item in updated
    )
    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/settings/set",
            form={"token": token, "tsigKeys": encoded},
        ),
        "settings/set",
    )
    print(f"Configured TSIG key {cfg.tsig_key_name} ({cfg.tsig_algorithm})")


def ensure_primary_zone(cfg: Config, token: str) -> None:
    """Create the cluster Primary zone if missing."""
    list_resp = require_ok(
        api_request(cfg.api_base, "GET", "/api/zones/list", params={"token": token}),
        "zones/list",
    )
    zones = {z.get("name", "").lower(): z for z in (list_resp.get("response") or {}).get("zones") or []}
    if cfg.zone.lower() in zones:
        print(f"Primary zone {cfg.zone} already exists")
        return

    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/zones/create",
            form={"token": token, "zone": cfg.zone, "type": "Primary"},
        ),
        f"zones/create ({cfg.zone})",
    )
    print(f"Created Primary zone {cfg.zone}")


def ensure_zone_options(cfg: Config, token: str) -> None:
    """Configure query, RFC 2136 TSIG updates, AXFR ACLs, and NOTIFY on the zone."""
    policies = "|".join(
        [
            f"{cfg.tsig_key_name}|{cfg.zone}|{cfg.allowed_record_types}",
            f"{cfg.tsig_key_name}|*.{cfg.zone}|{cfg.allowed_record_types}",
        ]
    )
    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/zones/options/set",
            form={
                "token": token,
                "zone": cfg.zone,
                "disabled": "false",
                "queryAccess": cfg.query_access,
                "update": "UseSpecifiedNetworkACL",
                "updateNetworkACL": cfg.update_network_acl,
                "updateSecurityPolicies": policies,
                "zoneTransfer": "UseSpecifiedNetworkACL",
                "zoneTransferNetworkACL": cfg.zone_transfer_network_acl,
                # Leave AXFR TSIG key names unset so secondary DNS servers pull via NAC
                # while dynamic updates strictly require TSIG via updateSecurityPolicies.
                "zoneTransferTsigKeyNames": "false",
                "notify": "SpecifiedNameServers",
                "notifyNameServers": cfg.notify_name_servers,
            },
        ),
        f"zones/options/set ({cfg.zone})",
    )
    print(f"Reconciled zone options for {cfg.zone}")


def main() -> int:
    """Run Technitium bootstrap reconciliation."""
    cfg = load_config()
    wait_for_ready(cfg)
    token = login_or_rotate_default(cfg)
    try:
        ensure_tsig_key(cfg, token)
        ensure_primary_zone(cfg, token)
        ensure_zone_options(cfg, token)
    finally:
        try:
            api_request(cfg.api_base, "GET", "/api/user/logout", params={"token": token})
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
