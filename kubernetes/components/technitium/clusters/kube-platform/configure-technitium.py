#!/usr/bin/env python3
"""Bootstrap Technitium DNS TSIG keys, parent zone, and isolated delegated tenant zones idempotently."""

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
class TenantZoneConfig:
    """Authoritative configuration for a single isolated tenant DNS zone."""

    zone: str
    tsig_key_name: str
    tsig_secret: str
    api_fqdn: str
    api_ipv6: str
    query_acl: str
    update_acl: str
    zone_transfer_acl: str


@dataclass(frozen=True)
class ServiceZoneConfig:
    """Authoritative configuration for a static delegated platform service apex zone."""

    zone: str
    ipv6: str
    query_acl: str


@dataclass(frozen=True)
class Config:
    """Configuration loaded from environment variables and mounted Secret files."""

    api_base: str
    zone: str
    dns_ipv6: str
    nameserver_fqdn: str
    query_access: str
    recursion: str
    allowed_record_types: str
    tsig_key_name: str
    tsig_algorithm: str
    tsig_secret: str
    admin_password: str
    ipv6_mode: str
    reverse_proxy_addresses: str
    sso_authority: str
    sso_client_id: str
    sso_client_secret: str
    sso_scopes: str
    sso_group_map: str
    update_network_acl: str
    zone_transfer_network_acl: str
    notify_name_servers: str | None
    soa_minimum_ttl: int
    query_access_shared_acl: str
    tenant_zones: tuple[TenantZoneConfig, ...]
    service_zones: tuple[ServiceZoneConfig, ...]
    ready_attempts: int
    ready_interval_seconds: int


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def read_secret(path: str, *, ready_attempts: int = 12, ready_interval_seconds: int = 5) -> str:
    """Read a trimmed secret value, waiting briefly if ESO is still syncing the mounted Secret."""
    target = Path(path)
    last_error = "file missing"
    for attempt in range(1, ready_attempts + 1):
        try:
            value = target.read_text(encoding="utf-8").strip()
            if value:
                return value
            last_error = f"Secret file is empty: {path}"
        except OSError as exc:
            last_error = str(exc)

        if attempt < ready_attempts:
            time.sleep(ready_interval_seconds)

    raise RuntimeError(f"Secret unavailable at {path}: {last_error}")


def load_config() -> Config:
    """Load runtime configuration from ConfigMap env vars and Secret files."""
    zone = require_env("CLUSTER_DOMAIN")
    ready_attempts = int(require_env("READY_ATTEMPTS"))
    ready_interval_seconds = int(require_env("READY_INTERVAL_SECONDS"))
    query_access_shared_acl = require_env("QUERY_ACCESS_SHARED_ACL")

    raw_tenants = json.loads(Path(require_env("TENANT_ZONES_PATH")).read_text(encoding="utf-8"))
    if not isinstance(raw_tenants, list) or not raw_tenants:
        raise RuntimeError("TENANT_ZONES_PATH must contain a non-empty JSON list")

    raw_services = json.loads(Path(require_env("SERVICE_ZONES_PATH")).read_text(encoding="utf-8"))
    if not isinstance(raw_services, list) or not raw_services:
        raise RuntimeError("SERVICE_ZONES_PATH must contain a non-empty JSON list")

    tenant_zones: list[TenantZoneConfig] = []
    for entry in raw_tenants:
        t_zone = str(entry["zone"]).strip()
        t_acl = str(entry["tenant_network_acl"]).strip()
        extra_q_acl = str(entry.get("extra_query_acl", "")).strip()
        q_parts = [query_access_shared_acl, t_acl]
        if extra_q_acl:
            q_parts.append(extra_q_acl)
        tenant_zones.append(
            TenantZoneConfig(
                zone=t_zone,
                tsig_key_name=str(entry["tsig_key_name"]).strip(),
                tsig_secret=read_secret(
                    str(entry["tsig_secret_path"]).strip(),
                    ready_attempts=min(ready_attempts, 24),
                    ready_interval_seconds=ready_interval_seconds,
                ),
                api_fqdn=f"api.{t_zone}",
                api_ipv6=str(entry["api_ipv6"]).strip(),
                query_acl=",".join(q_parts),
                update_acl=f"{t_acl},::1",
                zone_transfer_acl=f"{t_acl},::1",
            )
        )

    service_zones = tuple(
        ServiceZoneConfig(
            zone=str(entry["zone"]).strip(),
            ipv6=str(entry["ipv6"]).strip(),
            query_acl=f"{query_access_shared_acl},{str(entry['allowed_network_acl']).strip()}",
        )
        for entry in raw_services
    )

    return Config(
        api_base=require_env("TECHNITIUM_API_BASE").rstrip("/"),
        zone=zone,
        dns_ipv6=require_env("DNS_IPV6"),
        nameserver_fqdn=f"ns1.{zone}",
        query_access=require_env("QUERY_ACCESS"),
        recursion=require_env("RECURSION"),
        allowed_record_types=require_env("ALLOWED_RECORD_TYPES"),
        tsig_key_name=require_env("TSIG_KEY_NAME"),
        tsig_algorithm=require_env("TSIG_ALGORITHM"),
        tsig_secret=read_secret(
            require_env("TSIG_SECRET_PATH"),
            ready_attempts=ready_attempts,
            ready_interval_seconds=ready_interval_seconds,
        ),
        admin_password=read_secret(
            require_env("ADMIN_PASSWORD_PATH"),
            ready_attempts=ready_attempts,
            ready_interval_seconds=ready_interval_seconds,
        ),
        ipv6_mode=require_env("IPV6_MODE"),
        reverse_proxy_addresses=require_env("WEB_SERVICE_REVERSE_PROXY_ADDRESSES"),
        sso_authority=require_env("SSO_AUTHORITY"),
        sso_client_id=require_env("SSO_CLIENT_ID"),
        sso_client_secret=read_secret(
            require_env("SSO_CLIENT_SECRET_PATH"),
            ready_attempts=ready_attempts,
            ready_interval_seconds=ready_interval_seconds,
        ),
        sso_scopes=require_env("SSO_SCOPES"),
        sso_group_map=require_env("SSO_GROUP_MAP"),
        update_network_acl=require_env("UPDATE_NETWORK_ACL"),
        zone_transfer_network_acl=require_env("ZONE_TRANSFER_NETWORK_ACL"),
        notify_name_servers=os.environ.get("NOTIFY_NAME_SERVERS", "").strip() or None,
        soa_minimum_ttl=int(require_env("SOA_MINIMUM_TTL")),
        query_access_shared_acl=query_access_shared_acl,
        tenant_zones=tuple(tenant_zones),
        service_zones=service_zones,
        ready_attempts=ready_attempts,
        ready_interval_seconds=ready_interval_seconds,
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
    desired_entries = [
        {
            "keyName": cfg.tsig_key_name,
            "sharedSecret": cfg.tsig_secret,
            "algorithmName": cfg.tsig_algorithm,
        },
        *[
            {
                "keyName": tz.tsig_key_name,
                "sharedSecret": tz.tsig_secret,
                "algorithmName": cfg.tsig_algorithm,
            }
            for tz in cfg.tenant_zones
        ],
    ]
    desired_by_lower = {entry["keyName"].lower(): entry for entry in desired_entries}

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
    current_ipv6_mode = str(response.get("ipv6Mode", ""))
    ipv6_mode_changed = current_ipv6_mode.lower() != cfg.ipv6_mode.lower()
    desired_proxy_addrs = [a.strip() for a in cfg.reverse_proxy_addresses.split(",") if a.strip()]
    current_proxy_addrs = [str(a).strip() for a in (response.get("webServiceReverseProxyAddresses") or [])]
    proxy_addrs_changed = sorted(a.lower() for a in current_proxy_addrs) != sorted(
        a.lower() for a in desired_proxy_addrs
    )
    key_names = ", ".join(entry["keyName"] for entry in desired_entries)

    if not tsig_changed and not recursion_changed and not ipv6_mode_changed and not proxy_addrs_changed:
        print(
            f"TSIG keys ({key_names}), recursion={cfg.recursion}, ipv6Mode={cfg.ipv6_mode}, "
            f"and reverseProxyAddresses already configured"
        )
        return

    form: dict[str, str] = {"token": token}
    if tsig_changed:
        form["tsigKeys"] = "|".join(
            f"{item['keyName']}|{item['sharedSecret']}|{item['algorithmName']}" for item in updated
        )
    if recursion_changed:
        form["recursion"] = cfg.recursion
    if ipv6_mode_changed:
        form["ipv6Mode"] = cfg.ipv6_mode
    if proxy_addrs_changed:
        form["webServiceReverseProxyAddresses"] = ",".join(desired_proxy_addrs)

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
        f"Configured TSIG keys ({key_names}) with recursion={cfg.recursion}, "
        f"ipv6Mode={cfg.ipv6_mode}, reverseProxyAddresses={','.join(desired_proxy_addrs)}"
    )


def ensure_sso_settings(cfg: Config, token: str) -> None:
    """Reconcile Technitium OIDC Single Sign-On settings idempotently."""
    # Technitium diffs fields server-side and only restarts the web service when values change.
    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/admin/sso/set",
            form={
                "token": token,
                "ssoEnabled": "true",
                "ssoAuthority": cfg.sso_authority,
                "ssoClientId": cfg.sso_client_id,
                "ssoClientSecret": cfg.sso_client_secret,
                "ssoScopes": cfg.sso_scopes,
                "ssoAllowSignup": "true",
                "ssoAllowSignupOnlyForMappedUsers": "true",
                "ssoGroupMap": cfg.sso_group_map,
            },
        ),
        "admin/sso/set",
    )
    print(f"Reconciled Technitium OIDC SSO (client_id={cfg.sso_client_id}, group_map={cfg.sso_group_map})")


def zone_exists(token: str, api_base: str, zone_name: str) -> bool:
    """Return True if an authoritative zone exists, querying zones/options/get directly."""
    # Avoid zones/list because Technitium v15.6.2 can omit existing parent Primary zones.
    opts_resp = api_request(
        api_base,
        "GET",
        "/api/zones/options/get",
        params={"token": token, "zone": zone_name},
    )
    return opts_resp.get("status") == "ok"


def ensure_primary_zone(token: str, api_base: str, zone_name: str) -> None:
    """Create a Primary zone if missing."""
    if zone_exists(token, api_base, zone_name):
        print(f"Primary zone {zone_name} already exists")
        return

    create_resp = api_request(
        api_base,
        "POST",
        "/api/zones/create",
        form={
            "token": token,
            "zone": zone_name,
            "type": "Primary",
            "useSoaSerialDateScheme": "true",
        },
    )
    if create_resp.get("status") != "ok":
        msg = str(create_resp.get("errorMessage") or "")
        if "already exists" in msg.lower():
            print(f"Primary zone {zone_name} already exists")
            return
        require_ok(create_resp, f"zones/create ({zone_name})")
    print(f"Created Primary zone {zone_name}")


def ensure_soa_settings(cfg: Config, token: str, zone_name: str) -> None:
    """Ensure date-based SOA serials and negative-cache minimum TTL on an authoritative zone."""
    get_resp = require_ok(
        api_request(
            cfg.api_base,
            "GET",
            "/api/zones/records/get",
            params={"token": token, "zone": zone_name, "domain": zone_name},
        ),
        f"zones/records/get ({zone_name} SOA)",
    )
    records = ((get_resp.get("response") or {}).get("records")) or []
    target = zone_name.rstrip(".").lower()
    soa_rec = next(
        (
            r
            for r in records
            if str(r.get("type", "")).upper() == "SOA"
            and str(r.get("name", "")).rstrip(".").lower() == target
        ),
        None,
    )
    if soa_rec is None:
        raise RuntimeError(f"SOA record missing for Primary zone {zone_name}")

    rdata = soa_rec.get("rData") or {}
    if bool(rdata.get("useSerialDateScheme")) and int(rdata.get("minimum") or 0) == cfg.soa_minimum_ttl:
        return

    min_date_serial = int(time.strftime("%Y%m%d01", time.gmtime()))
    new_serial = max(int(rdata.get("serial") or 0) + 1, min_date_serial)
    require_ok(
        api_request(
            cfg.api_base,
            "POST",
            "/api/zones/records/update",
            form={
                "token": token,
                "zone": zone_name,
                "domain": zone_name,
                "type": "SOA",
                "ttl": str(soa_rec.get("ttl") or 900),
                "primaryNameServer": str(rdata["primaryNameServer"]),
                "responsiblePerson": str(rdata["responsiblePerson"]),
                "serial": str(new_serial),
                "refresh": str(rdata["refresh"]),
                "retry": str(rdata["retry"]),
                "expire": str(rdata["expire"]),
                "minimum": str(cfg.soa_minimum_ttl),
                "useSerialDateScheme": "true",
            },
        ),
        f"zones/records/update ({zone_name} SOA)",
    )
    print(f"Updated SOA for {zone_name} (serial {new_serial}, minimum {cfg.soa_minimum_ttl}s)")


def configure_zone_options(
    cfg: Config,
    token: str,
    *,
    zone_name: str,
    query_access: str,
    query_access_acl: str | None,
    tsig_key_name: str | None,
    update_acl: str | None,
    zone_transfer_acl: str | None,
    zone_transfer_tsig_key_name: str | None,
    notify_servers: str | None,
) -> None:
    """Configure query ACL, optional RFC 2136 TSIG updates, AXFR ACLs/TSIG, and optional NOTIFY on a Primary zone."""
    form: dict[str, str] = {
        "token": token,
        "zone": zone_name,
        "disabled": "false",
        "queryAccess": query_access,
        "notify": "SpecifiedNameServers" if notify_servers else "None",
    }
    if query_access == "UseSpecifiedNetworkACL" and query_access_acl:
        form["queryAccessNetworkACL"] = query_access_acl

    if tsig_key_name and update_acl:
        form["update"] = "UseSpecifiedNetworkACL"
        form["updateNetworkACL"] = update_acl
        form["updateSecurityPolicies"] = "|".join(
            [
                f"{tsig_key_name}|{zone_name}|{cfg.allowed_record_types}",
                f"{tsig_key_name}|*.{zone_name}|{cfg.allowed_record_types}",
            ]
        )
    else:
        form["update"] = "Deny"
        form["updateSecurityPolicies"] = "false"

    if zone_transfer_acl:
        form["zoneTransfer"] = "UseSpecifiedNetworkACL"
        form["zoneTransferNetworkACL"] = zone_transfer_acl
        form["zoneTransferTsigKeyNames"] = zone_transfer_tsig_key_name or "false"
    else:
        form["zoneTransfer"] = "Deny"
        form["zoneTransferTsigKeyNames"] = "false"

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


def cleanup_delegated_parent_records(
    cfg: Config,
    token: str,
    *,
    parent_zone: str,
    delegated_fqdn: str,
) -> None:
    """Remove stale A/AAAA/CNAME/TXT records in the parent zone that would conflict with NS delegation."""
    get_resp = require_ok(
        api_request(
            cfg.api_base,
            "GET",
            "/api/zones/records/get",
            params={"token": token, "zone": parent_zone, "domain": parent_zone, "listZone": "true"},
        ),
        f"zones/records/get ({parent_zone} listZone)",
    )
    records = ((get_resp.get("response") or {}).get("records")) or []
    target = delegated_fqdn.rstrip(".").lower()
    txt_names = {f"_externaldns.{prefix}{target}" for prefix in ("", "a-", "aaaa-", "cname-", "txt-")}

    for rec in records:
        rec_name = str(rec.get("name", "")).rstrip(".").lower()
        rec_type = str(rec.get("type", "")).upper()
        rdata = rec.get("rData") or {}

        should_delete = (rec_name == target and rec_type in ("A", "AAAA", "TXT", "CNAME")) or (
            rec_type == "TXT" and rec_name in txt_names
        )
        if not should_delete:
            continue

        form: dict[str, str] = {
            "token": token,
            "zone": parent_zone,
            "domain": rec_name,
            "type": rec_type,
        }
        if rec_type in ("A", "AAAA"):
            form["ipAddress"] = str(rdata.get("ipAddress", ""))
        elif rec_type == "TXT":
            chars_b64 = rdata.get("characterStringsBase64") or []
            form["characterStringsBase64"] = ",".join(str(x) for x in chars_b64)
        elif rec_type == "CNAME":
            form["cname"] = str(rdata.get("cname", ""))

        require_ok(
            api_request(cfg.api_base, "POST", "/api/zones/records/delete", form=form),
            f"zones/records/delete ({parent_zone} {rec_name} {rec_type})",
        )
        print(f"Removed stale {rec_type} record {rec_name} from parent zone {parent_zone}")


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
        ensure_soa_settings(cfg, token, cfg.zone)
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

        # Clean stale records and add parent NS delegations BEFORE creating delegated service zones.
        for sz in cfg.service_zones:
            cleanup_delegated_parent_records(
                cfg,
                token,
                parent_zone=cfg.zone,
                delegated_fqdn=sz.zone,
            )
            if not zone_exists(token, cfg.api_base, sz.zone):
                ensure_record(
                    cfg,
                    token,
                    zone=cfg.zone,
                    domain=sz.zone,
                    record_type="NS",
                    ttl=3600,
                    rdata_field="nameServer",
                    rdata_value=cfg.nameserver_fqdn,
                )
            ensure_primary_zone(token, cfg.api_base, sz.zone)
            ensure_soa_settings(cfg, token, sz.zone)
            configure_zone_options(
                cfg,
                token,
                zone_name=sz.zone,
                query_access="UseSpecifiedNetworkACL",
                query_access_acl=sz.query_acl,
                tsig_key_name=None,
                update_acl=None,
                zone_transfer_acl=None,
                zone_transfer_tsig_key_name=None,
                notify_servers=None,
            )
            ensure_record(
                cfg,
                token,
                zone=sz.zone,
                domain=sz.zone,
                record_type="NS",
                ttl=3600,
                rdata_field="nameServer",
                rdata_value=cfg.nameserver_fqdn,
            )
            ensure_record(
                cfg,
                token,
                zone=sz.zone,
                domain=sz.zone,
                record_type="AAAA",
                ttl=300,
                rdata_field="ipAddress",
                rdata_value=sz.ipv6,
            )

        configure_zone_options(
            cfg,
            token,
            zone_name=cfg.zone,
            query_access=cfg.query_access,
            query_access_acl=cfg.query_access_shared_acl if cfg.query_access == "UseSpecifiedNetworkACL" else None,
            tsig_key_name=cfg.tsig_key_name,
            update_acl=cfg.update_network_acl,
            zone_transfer_acl=cfg.zone_transfer_network_acl,
            zone_transfer_tsig_key_name=cfg.tsig_key_name,
            notify_servers=cfg.notify_name_servers,
        )

        for tz in cfg.tenant_zones:
            if not zone_exists(token, cfg.api_base, tz.zone):
                ensure_record(
                    cfg,
                    token,
                    zone=cfg.zone,
                    domain=tz.zone,
                    record_type="NS",
                    ttl=3600,
                    rdata_field="nameServer",
                    rdata_value=cfg.nameserver_fqdn,
                )

            ensure_primary_zone(token, cfg.api_base, tz.zone)
            ensure_soa_settings(cfg, token, tz.zone)
            configure_zone_options(
                cfg,
                token,
                zone_name=tz.zone,
                query_access="UseSpecifiedNetworkACL",
                query_access_acl=tz.query_acl,
                tsig_key_name=tz.tsig_key_name,
                update_acl=tz.update_acl,
                zone_transfer_acl=tz.zone_transfer_acl,
                zone_transfer_tsig_key_name=tz.tsig_key_name,
                notify_servers=None,
            )
            ensure_record(
                cfg,
                token,
                zone=tz.zone,
                domain=tz.zone,
                record_type="NS",
                ttl=3600,
                rdata_field="nameServer",
                rdata_value=cfg.nameserver_fqdn,
            )
            ensure_record(
                cfg,
                token,
                zone=tz.zone,
                domain=tz.api_fqdn,
                record_type="AAAA",
                ttl=300,
                rdata_field="ipAddress",
                rdata_value=tz.api_ipv6,
            )

        # Configure SSO last because Technitium asynchronously restarts its web service when SSO changes.
        ensure_sso_settings(cfg, token)
    finally:
        try:
            api_request(cfg.api_base, "GET", "/api/user/logout", params={"token": token})
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
