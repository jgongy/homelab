#!/usr/bin/env python3
"""Bootstrap Technitium DNS TSIG keys, parent zone, and delegated tenant zone idempotently."""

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
    dns_ipv4: str
    dns_ipv6: str
    nameserver_fqdn: str
    query_access: str
    recursion: str
    allowed_record_types: str
    tsig_key_name: str
    tsig_algorithm: str
    tsig_secret: str
    internal_tsig_key_name: str
    internal_tsig_secret: str
    internal_zone: str
    internal_api_fqdn: str
    internal_api_ipv4: str
    internal_api_ipv6: str
    admin_password: str
    update_network_acl: str
    zone_transfer_network_acl: str
    internal_update_network_acl: str
    internal_zone_transfer_network_acl: str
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
    zone = require_env("CLUSTER_DOMAIN")
    internal_zone = require_env("INTERNAL_TSIG_ZONE")
    return Config(
        api_base=require_env("TECHNITIUM_API_BASE").rstrip("/"),
        zone=zone,
        dns_ipv4=require_env("DNS_IPV4"),
        dns_ipv6=require_env("DNS_IPV6"),
        nameserver_fqdn=f"ns1.{zone}",
        query_access=require_env("QUERY_ACCESS"),
        recursion=require_env("RECURSION"),
        allowed_record_types=require_env("ALLOWED_RECORD_TYPES"),
        tsig_key_name=require_env("TSIG_KEY_NAME"),
        tsig_algorithm=require_env("TSIG_ALGORITHM"),
        tsig_secret=read_secret(require_env("TSIG_SECRET_PATH")),
        internal_tsig_key_name=require_env("INTERNAL_TSIG_KEY_NAME"),
        internal_tsig_secret=read_secret(require_env("INTERNAL_TSIG_SECRET_PATH")),
        internal_zone=internal_zone,
        internal_api_fqdn=f"api.{internal_zone}",
        internal_api_ipv4=require_env("INTERNAL_API_IPV4"),
        internal_api_ipv6=require_env("INTERNAL_API_IPV6"),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        update_network_acl=require_env("UPDATE_NETWORK_ACL"),
        zone_transfer_network_acl=require_env("ZONE_TRANSFER_NETWORK_ACL"),
        internal_update_network_acl=require_env("INTERNAL_UPDATE_NETWORK_ACL"),
        internal_zone_transfer_network_acl=require_env("INTERNAL_ZONE_TRANSFER_NETWORK_ACL"),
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
    """Poll Technitium /api/status endpoint until the HTTP Admin API is ready."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            resp = api_request(cfg.api_base, "GET", "/api/status")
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


def ensure_server_settings(cfg: Config, token: str) -> None:
    """Idempotently register ExternalDNS TSIG keys and server recursion policy."""
    settings_resp = require_ok(
        api_request(cfg.api_base, "GET", "/api/settings/get", params={"token": token}),
        "settings/get",
    )
    response = settings_resp.get("response") or {}
    existing = list(response.get("tsigKeys") or [])
    desired_by_lower = {
        cfg.tsig_key_name.lower(): {
            "keyName": cfg.tsig_key_name,
            "sharedSecret": cfg.tsig_secret,
            "algorithmName": cfg.tsig_algorithm,
        },
        cfg.internal_tsig_key_name.lower(): {
            "keyName": cfg.internal_tsig_key_name,
            "sharedSecret": cfg.internal_tsig_secret,
            "algorithmName": cfg.tsig_algorithm,
        },
    }

    updated: list[dict[str, str]] = []
    seen_lower: set[str] = set()
    tsig_changed = False
    for entry in existing:
        lower_name = str(entry.get("keyName", "")).lower()
        if lower_name in desired_by_lower:
            seen_lower.add(lower_name)
            desired_entry = desired_by_lower[lower_name]
            updated.append(desired_entry)
            if (
                entry.get("keyName") != desired_entry["keyName"]
                or entry.get("sharedSecret") != desired_entry["sharedSecret"]
                or entry.get("algorithmName") != desired_entry["algorithmName"]
            ):
                tsig_changed = True
        else:
            updated.append(entry)

    for lower_name, desired_entry in desired_by_lower.items():
        if lower_name not in seen_lower:
            updated.append(desired_entry)
            tsig_changed = True

    current_recursion = str(response.get("recursion", ""))
    recursion_changed = current_recursion != cfg.recursion

    if not tsig_changed and not recursion_changed:
        print(
            f"TSIG keys ({cfg.tsig_key_name}, {cfg.internal_tsig_key_name}) "
            f"and recursion={cfg.recursion} already configured"
        )
        return

    form: dict[str, str] = {"token": token}
    if tsig_changed:
        form["tsigKeys"] = "|".join(
            f"{item['keyName']}|{item['sharedSecret']}|{item['algorithmName']}" for item in updated
        )
    if recursion_changed:
        form["recursion"] = cfg.recursion

    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/settings/set",
            form=form,
        ),
        "settings/set",
    )
    print(
        f"Configured TSIG keys ({cfg.tsig_key_name}, {cfg.internal_tsig_key_name}) "
        f"with recursion={cfg.recursion}"
    )


def ensure_primary_zone(token: str, api_base: str, zone_name: str) -> None:
    """Create a Primary zone if missing."""
    list_resp = require_ok(
        api_request(api_base, "GET", "/api/zones/list", params={"token": token}),
        "zones/list",
    )
    zones = {z.get("name", "").lower(): z for z in (list_resp.get("response") or {}).get("zones") or []}
    if zone_name.lower() in zones:
        print(f"Primary zone {zone_name} already exists")
        return

    require_ok(
        api_request(
            api_base,
            "POST",
            "/api/zones/create",
            form={"token": token, "zone": zone_name, "type": "Primary"},
        ),
        f"zones/create ({zone_name})",
    )
    print(f"Created Primary zone {zone_name}")


def configure_zone_options(
    cfg: Config,
    token: str,
    *,
    zone_name: str,
    tsig_key_name: str,
    update_acl: str,
    zone_transfer_acl: str,
    notify_servers: str | None,
) -> None:
    """Configure query, RFC 2136 TSIG updates, AXFR ACLs, and optional NOTIFY on a Primary zone."""
    policies = "|".join(
        [
            f"{tsig_key_name}|{zone_name}|{cfg.allowed_record_types}",
            f"{tsig_key_name}|*.{zone_name}|{cfg.allowed_record_types}",
        ]
    )
    form = {
        "token": token,
        "zone": zone_name,
        "disabled": "false",
        "queryAccess": cfg.query_access,
        "update": "UseSpecifiedNetworkACL",
        "updateNetworkACL": update_acl,
        "updateSecurityPolicies": policies,
        "zoneTransfer": "UseSpecifiedNetworkACL",
        "zoneTransferNetworkACL": zone_transfer_acl,
        # Leave AXFR TSIG key names unset so secondary/delegated readers pull via NAC
        # while dynamic updates strictly require TSIG via updateSecurityPolicies.
        "zoneTransferTsigKeyNames": "false",
        "notify": "SpecifiedNameServers" if notify_servers else "None",
    }
    if notify_servers:
        form["notifyNameServers"] = notify_servers

    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/zones/options/set",
            form=form,
        ),
        f"zones/options/set ({zone_name})",
    )
    print(f"Reconciled zone options for {zone_name}")


def ensure_record(
    cfg: Config,
    token: str,
    *,
    zone: str,
    domain: str,
    record_type: str,
    ttl: int,
    rdata_field: str,
    rdata_value: str,
) -> None:
    """Idempotently ensure a single authoritative DNS record exists with the exact desired value."""
    get_resp = require_ok(
        api_request(
            cfg.api_base,
            "GET",
            "/api/zones/records/get",
            params={"token": token, "zone": zone, "domain": domain},
        ),
        f"zones/records/get ({zone} {domain})",
    )
    records = ((get_resp.get("response") or {}).get("records")) or []
    matching = [
        r
        for r in records
        if str(r.get("type", "")).upper() == record_type.upper()
        and str(r.get("name", "")).rstrip(".").lower() == domain.rstrip(".").lower()
    ]
    if len(matching) == 1:
        r = matching[0]
        cur_val = str((r.get("rData") or {}).get(rdata_field, "")).rstrip(".")
        if cur_val.lower() == rdata_value.rstrip(".").lower() and int(r.get("ttl") or 0) == ttl:
            return

    form = {
        "token": token,
        "zone": zone,
        "domain": domain,
        "type": record_type,
        "ttl": str(ttl),
        "overwrite": "true",
    }
    if record_type.upper() in ("A", "AAAA"):
        form["ipAddress"] = rdata_value
    elif record_type.upper() == "NS":
        form["nameServer"] = rdata_value
    else:
        raise RuntimeError(f"Unsupported record_type: {record_type}")

    require_ok(
        api_request(cfg.api_base, "POST", "/api/zones/records/add", form=form),
        f"zones/records/add ({zone} {domain} {record_type})",
    )
    print(f"Reconciled {record_type} record {domain} -> {rdata_value} in zone {zone}")


def main() -> int:
    """Run Technitium bootstrap reconciliation."""
    cfg = load_config()
    wait_for_ready(cfg)
    token = login_or_rotate_default(cfg)
    try:
        ensure_server_settings(cfg, token)

        ensure_primary_zone(token, cfg.api_base, cfg.zone)
        configure_zone_options(
            cfg,
            token,
            zone_name=cfg.zone,
            tsig_key_name=cfg.tsig_key_name,
            update_acl=cfg.update_network_acl,
            zone_transfer_acl=cfg.zone_transfer_network_acl,
            notify_servers=cfg.notify_name_servers,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.zone,
            domain=cfg.nameserver_fqdn,
            record_type="A",
            ttl=3600,
            rdata_field="ipAddress",
            rdata_value=cfg.dns_ipv4,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.zone,
            domain=cfg.nameserver_fqdn,
            record_type="AAAA",
            ttl=3600,
            rdata_field="ipAddress",
            rdata_value=cfg.dns_ipv6,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.zone,
            domain=cfg.internal_zone,
            record_type="NS",
            ttl=3600,
            rdata_field="nameServer",
            rdata_value=cfg.nameserver_fqdn,
        )

        ensure_primary_zone(token, cfg.api_base, cfg.internal_zone)
        configure_zone_options(
            cfg,
            token,
            zone_name=cfg.internal_zone,
            tsig_key_name=cfg.internal_tsig_key_name,
            update_acl=cfg.internal_update_network_acl,
            zone_transfer_acl=cfg.internal_zone_transfer_network_acl,
            notify_servers=None,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.internal_zone,
            domain=cfg.internal_zone,
            record_type="NS",
            ttl=3600,
            rdata_field="nameServer",
            rdata_value=cfg.nameserver_fqdn,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.internal_zone,
            domain=cfg.internal_api_fqdn,
            record_type="A",
            ttl=300,
            rdata_field="ipAddress",
            rdata_value=cfg.internal_api_ipv4,
        )
        ensure_record(
            cfg,
            token,
            zone=cfg.internal_zone,
            domain=cfg.internal_api_fqdn,
            record_type="AAAA",
            ttl=300,
            rdata_field="ipAddress",
            rdata_value=cfg.internal_api_ipv6,
        )
    finally:
        try:
            api_request(cfg.api_base, "GET", "/api/user/logout", params={"token": token})
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
