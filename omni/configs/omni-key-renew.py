#!/usr/bin/env python3
"""Synchronize and rotate Sidero Omni service account keys and OpenBao mTLS cert."""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
import re
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request

ENV_KEY_NAME = "OMNI_SERVICE_ACCOUNT_KEY"
IDENTITY_RESOURCE = "Identities.omni.sidero.dev"
SA_STATUS_RESOURCE = "ServiceAccountStatuses.omni.sidero.dev"
SA_DOMAIN = "serviceaccount.omni.sidero.dev"
INFRA_SA_DOMAIN = f"infra-provider.{SA_DOMAIN}"
KEY_ID_RE = re.compile(r'public key ID "([^"]+)"')
GPG_BIN = "/usr/bin/gpg"
OPENSSL_BIN = "/usr/bin/openssl"
SYSTEMCTL_BIN = "/usr/bin/systemctl"


@dataclass(frozen=True)
class OmniConfig:
    """Omni endpoint and CLI location."""

    endpoint: str
    omnictl_bin: str
    published_endpoint: str | None = None


@dataclass(frozen=True)
class OpenBaoConfig:
    """OpenBao mTLS connection and path settings."""

    mtls_url: str
    auth_role: str
    pki_role: str
    common_name: str
    cert_path: str
    cert_ttl: str
    cert_renew_before_seconds: int
    kv_mount: str
    sa_kv_prefix: str

    @property
    def pki_issue_path(self) -> str:
        return f"/v1/pki-mtls/issue/{self.pki_role}"

    def sa_data_path(self, name: str) -> str:
        prefix = self.sa_kv_prefix.strip("/")
        return f"/v1/{self.kv_mount}/data/{prefix}/{name}"

    def sa_metadata_path(self, name: str) -> str:
        prefix = self.sa_kv_prefix.strip("/")
        return f"/v1/{self.kv_mount}/metadata/{prefix}/{name}"


@dataclass(frozen=True)
class LocalAccount:
    """Host-local Omni service account stored in an env file."""

    name: str
    env_path: str
    ttl_hours: int
    renew_before_hours: int
    service: str | None = None

    def full_id(self, *, infra_provider: bool = False) -> str:
        domain = INFRA_SA_DOMAIN if infra_provider else SA_DOMAIN
        return f"{self.name}@{domain}"

    def display_name(self, *, infra_provider: bool = False) -> str:
        return f"infra-provider:{self.name}" if infra_provider else self.name


@dataclass(frozen=True)
class ManagedAccount:
    """External automation service account synced to OpenBao KV."""

    name: str
    role: str
    ttl_hours: int
    renew_before_hours: int

    @property
    def full_id(self) -> str:
        return f"{self.name}@{SA_DOMAIN}"


@dataclass(frozen=True)
class Config:
    """Top-level key-rotator runtime configuration."""

    omni: OmniConfig
    openbao: OpenBaoConfig
    key_rotator: LocalAccount
    infra_providers: tuple[LocalAccount, ...]
    managed_service_accounts: tuple[ManagedAccount, ...]

    @classmethod
    def from_file(cls, path: str) -> Config:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        raw_providers = raw.get("infra_providers")
        if raw_providers is None and "infra_provider" in raw:
            raw_providers = [raw["infra_provider"]]
        return cls(
            omni=OmniConfig(**raw["omni"]),
            openbao=OpenBaoConfig(**raw["openbao"]),
            key_rotator=LocalAccount(**raw["key_rotator"]),
            infra_providers=tuple(LocalAccount(**entry) for entry in (raw_providers or ())),
            managed_service_accounts=tuple(
                ManagedAccount(**entry) for entry in raw.get("managed_service_accounts", [])
            ),
        )


@dataclass(frozen=True)
class AccountStatus:
    """Observed role and latest public key expiration from Omni."""

    role: str
    latest_expiration: datetime | None

    def is_expiring(self, now: datetime, renew_before_hours: int) -> bool:
        if self.latest_expiration is None:
            return True
        return (self.latest_expiration - now) < timedelta(hours=renew_before_hours)


@dataclass(frozen=True)
class IssuedKey:
    """Newly generated Omni service account key metadata."""

    secret: str
    key_id: str
    expires_at: str


def atomic_write_secret(path: str, content: str) -> None:
    """Atomically write sensitive content to path with 0600 permissions."""
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def read_env_sa_key(path: str) -> str:
    """Read OMNI_SERVICE_ACCOUNT_KEY from a host env file."""
    prefix = f"{ENV_KEY_NAME}="
    with open(path, encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if line.startswith(prefix):
                value = line[len(prefix) :].strip()
                if value:
                    return value
    raise RuntimeError(f"{ENV_KEY_NAME} missing from {path}")


def read_sa_key_expiration(env_path: str) -> datetime | None:
    """Read the PGP key expiration timestamp directly from an Omni SA env file."""
    if not os.path.exists(env_path):
        return None
    sa_key = read_env_sa_key(env_path)
    pgp_key = json.loads(base64.b64decode(sa_key)).get("pgp_key", "")
    if not pgp_key:
        return None
    with tempfile.TemporaryDirectory(prefix="omni-gpg-") as tmpdir:
        proc = subprocess.run(
            [GPG_BIN, "--homedir", tmpdir, "--batch", "--quiet", "--with-colons", "--import-options", "show-only", "--import"],
            input=pgp_key,
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
    for line in proc.stdout.splitlines():
        if line.startswith(("sec:", "pub:")):
            fields = line.split(":")
            if len(fields) > 6 and fields[6].isdigit():
                return datetime.fromtimestamp(int(fields[6]), tz=timezone.utc)
    return None


def redact_secrets(text: str) -> str:
    """Redact service account secret lines before surfacing command output."""
    prefix = f"{ENV_KEY_NAME}="
    return "\n".join(
        f"{prefix}[REDACTED]" if prefix in line else line
        for line in text.splitlines()
    )


def parse_json_stream(text: str) -> list[dict]:
    """Decode zero or more concatenated JSON objects emitted by omnictl."""
    decoder = json.JSONDecoder()
    items: list[dict] = []
    idx, length = 0, len(text)
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, idx = decoder.raw_decode(text, idx)
        if isinstance(obj, list):
            items.extend(entry for entry in obj if isinstance(entry, dict))
        elif isinstance(obj, dict):
            items.append(obj)
    return items


def parse_timestamp(value: object) -> datetime | None:
    """Parse RFC3339 string or protobuf {seconds} dict as UTC datetime."""
    if isinstance(value, str) and value:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        dt = datetime.fromisoformat(normalized)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if isinstance(value, dict) and "seconds" in value:
        return datetime.fromtimestamp(int(value["seconds"]), tz=timezone.utc)
    return None


def parse_issued_key(stdout: str, stderr: str, ttl_hours: int) -> IssuedKey:
    """Extract newly issued key and metadata from omnictl create/renew output."""
    match = re.search(rf"^{re.escape(ENV_KEY_NAME)}=(.+)$", stdout, re.MULTILINE)
    if not match or not match.group(1).strip():
        raise RuntimeError(f"{ENV_KEY_NAME} missing from omnictl output")
    key_id_match = KEY_ID_RE.search(f"{stdout}\n{stderr}")
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat().replace("+00:00", "Z")
    return IssuedKey(
        secret=match.group(1).strip(),
        key_id=key_id_match.group(1) if key_id_match else "",
        expires_at=expires_at,
    )


class OmniClient:
    """Wrapper around omnictl passing credentials strictly via environment."""

    def __init__(self, cfg: OmniConfig, sa_key: str) -> None:
        self.cfg = cfg
        self.sa_key = sa_key

    def _run(self, args: list[str], sa_key_override: str | None = None) -> tuple[str, str]:
        with tempfile.TemporaryDirectory(prefix="omni-ctl-") as tmpdir:
            env = {
                "PATH": os.environ.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
                "HOME": tmpdir,
                "OMNI_ENDPOINT": self.cfg.endpoint,
                ENV_KEY_NAME: sa_key_override or self.sa_key,
            }
            proc = subprocess.run(
                [self.cfg.omnictl_bin, *args],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        if proc.returncode != 0:
            detail = redact_secrets((proc.stderr or proc.stdout).strip())
            raise RuntimeError(f"omnictl {' '.join(args)} failed ({proc.returncode}): {detail}")
        return proc.stdout, proc.stderr

    def list_identities(self) -> set[str]:
        stdout, _ = self._run(["get", IDENTITY_RESOURCE, "-o", "json"])
        return {
            full_id
            for item in parse_json_stream(stdout)
            if (full_id := (item.get("metadata") or {}).get("id", ""))
        }

    def list_statuses(self, sa_key_override: str | None = None) -> dict[str, AccountStatus]:
        stdout, _ = self._run(["get", SA_STATUS_RESOURCE, "-o", "json"], sa_key_override=sa_key_override)
        statuses: dict[str, AccountStatus] = {}
        for item in parse_json_stream(stdout):
            full_id = (item.get("metadata") or {}).get("id", "")
            if not full_id:
                continue
            spec = item.get("spec") or {}
            raw_keys = spec.get("public_keys") or spec.get("publicKeys") or spec.get("publickeys") or []
            expirations = [
                parsed
                for entry in raw_keys
                if isinstance(entry, dict)
                if (parsed := parse_timestamp(entry.get("expiration"))) is not None
            ]
            latest = max(expirations) if expirations else parse_timestamp(spec.get("expiration"))
            statuses[full_id] = AccountStatus(role=str(spec.get("role", "")), latest_expiration=latest)
        return statuses

    def create_account(self, name: str, role: str, ttl_hours: int) -> IssuedKey:
        out, err = self._run(
            ["serviceaccount", "create", "--use-user-role=false", "--role", role, "--ttl", f"{ttl_hours}h", name]
        )
        return parse_issued_key(out, err, ttl_hours)

    def create_infra_provider(self, name: str, ttl_hours: int) -> IssuedKey:
        out, err = self._run(["infraprovider", "create", name, "--ttl", f"{ttl_hours}h"])
        return parse_issued_key(out, err, ttl_hours)

    def renew_account(self, name: str, ttl_hours: int, *, infra_provider: bool = False) -> IssuedKey:
        cmd = ["infraprovider", "renewkey"] if infra_provider else ["serviceaccount", "renew"]
        out, err = self._run([*cmd, name, "--ttl", f"{ttl_hours}h"])
        return parse_issued_key(out, err, ttl_hours)


class OpenBaoClient:
    """Context-managed OpenBao mTLS client with automatic token revocation."""

    def __init__(self, cfg: OpenBaoConfig) -> None:
        self.cfg = cfg
        self.token: str | None = None
        self.refresh_tls_context()

    def refresh_tls_context(self) -> None:
        ctx = ssl.create_default_context()
        ctx.load_cert_chain(certfile=self.cfg.cert_path)
        self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))

    def __enter__(self) -> OpenBaoClient:
        _, body = self._request("POST", "/v1/auth/cert/login", payload={"name": self.cfg.auth_role})
        token = ((body or {}).get("auth") or {}).get("client_token", "")
        if not token:
            raise RuntimeError("OpenBao auth/cert/login response did not contain client_token")
        self.token = token
        return self

    def __exit__(self, *_: object) -> None:
        if not self.token:
            return
        try:
            self._request("POST", "/v1/auth/token/revoke-self", token=self.token)
        except Exception:
            pass
        finally:
            self.token = None

    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        payload: dict | None = None,
        allowed_statuses: tuple[int, ...] = (200, 204),
    ) -> tuple[int, dict | None]:
        headers = {"Accept": "application/json"}
        data: bytes | None = None
        if token:
            headers["X-Vault-Token"] = token
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        url = f"{self.cfg.mtls_url.rstrip('/')}/{path.lstrip('/')}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", errors="replace")
            if err.code in allowed_statuses:
                return err.code, (json.loads(raw) if raw else None)
            raise RuntimeError(f"OpenBao {method} {path} returned HTTP {err.code}: {raw}") from err

    def issue_client_cert(self) -> str:
        _, issued = self._request(
            "POST",
            self.cfg.pki_issue_path,
            token=self.token,
            payload={"common_name": self.cfg.common_name, "ttl": self.cfg.cert_ttl},
        )
        data = (issued or {}).get("data") or {}
        return f"{data['certificate'].strip()}\n{data['issuing_ca'].strip()}\n{data['private_key'].strip()}\n"

    def write_sa_key(self, name: str, endpoint: str, role: str, issued: IssuedKey) -> None:
        self._request(
            "POST",
            self.cfg.sa_data_path(name),
            token=self.token,
            payload={
                "data": {
                    "endpoint": endpoint,
                    "service_account_key": issued.secret,
                    "role": role,
                    "public_key_id": issued.key_id,
                    "expires_at": issued.expires_at,
                }
            },
        )

    def sa_secret_missing(self, name: str) -> bool:
        status, meta = self._request(
            "GET",
            self.cfg.sa_metadata_path(name),
            token=self.token,
            allowed_statuses=(200, 404),
        )
        if status == 404 or not meta:
            return True
        data = meta.get("data") or {}
        ver = (data.get("versions") or {}).get(str(data.get("current_version", 0))) or {}
        return not ver or bool(ver.get("destroyed")) or ver.get("deletion_time") not in ("", None)


def mtls_cert_needs_renewal(cert_path: str, renew_before_seconds: int) -> bool:
    """Return True when the mTLS client bundle is missing or within renewal threshold."""
    if not os.path.exists(cert_path):
        return True
    proc = subprocess.run(
        [OPENSSL_BIN, "x509", "-in", cert_path, "-noout", "-checkend", str(renew_before_seconds)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    return proc.returncode != 0


def renew_mtls_cert_if_needed(cfg: Config, bao: OpenBaoClient, forced: set[str]) -> list[str]:
    """Self-renew the OpenBao mTLS client certificate before expiration."""
    if "mtls" not in forced and not mtls_cert_needs_renewal(
        cfg.openbao.cert_path, cfg.openbao.cert_renew_before_seconds
    ):
        return []
    atomic_write_secret(cfg.openbao.cert_path, bao.issue_client_cert())
    bao.refresh_tls_context()
    return ["renewed:mtls"]


def sync_infra_providers(
    cfg: Config,
    omni: OmniClient,
    identities: set[str],
    now: datetime,
    forced: set[str],
) -> list[str]:
    """Create missing Proxmox infra providers and renew keys nearing expiry."""
    actions: list[str] = []
    for acct in cfg.infra_providers:
        full_id = acct.full_id(infra_provider=True)
        display = acct.display_name(infra_provider=True)
        if full_id not in identities:
            issued = omni.create_infra_provider(acct.name, acct.ttl_hours)
            action = f"created:{display}"
        else:
            is_forced = acct.name in forced or display in forced
            exp = read_sa_key_expiration(acct.env_path)
            is_expiring = exp is None or (exp - now) < timedelta(hours=acct.renew_before_hours)
            if not (is_forced or is_expiring):
                continue
            issued = omni.renew_account(acct.name, acct.ttl_hours, infra_provider=True)
            action = f"renewed:{display}"

        atomic_write_secret(acct.env_path, f"{ENV_KEY_NAME}={issued.secret}\n")
        if acct.service:
            subprocess.run([SYSTEMCTL_BIN, "restart", acct.service], check=True, timeout=60)
        actions.append(action)
    return actions


def sync_managed_accounts(
    cfg: Config,
    omni: OmniClient,
    bao: OpenBaoClient,
    statuses: dict[str, AccountStatus],
    now: datetime,
    forced: set[str],
) -> list[str]:
    """Create missing managed service accounts and renew keys nearing expiry or absent in OpenBao."""
    actions: list[str] = []
    for acct in cfg.managed_service_accounts:
        status = statuses.get(acct.full_id)
        if status is None:
            issued = omni.create_account(acct.name, acct.role, acct.ttl_hours)
            label = f"created:{acct.name}"
        else:
            if status.role != acct.role:
                raise RuntimeError(f"{acct.full_id} has role {status.role!r} in Omni, expected {acct.role!r}")
            needs_refresh = (
                acct.name in forced
                or status.is_expiring(now, acct.renew_before_hours)
                or bao.sa_secret_missing(acct.name)
            )
            if not needs_refresh:
                continue
            issued = omni.renew_account(acct.name, acct.ttl_hours)
            label = f"renewed:{acct.name}"

        bao.write_sa_key(acct.name, cfg.omni.published_endpoint or cfg.omni.endpoint, acct.role, issued)
        actions.append(label)
    return actions


def renew_key_rotator_if_needed(
    cfg: Config,
    omni: OmniClient,
    statuses: dict[str, AccountStatus],
    now: datetime,
    forced: set[str],
) -> list[str]:
    """Self-renew key-rotator last, verifying the new key before updating disk."""
    acct = cfg.key_rotator
    full_id = acct.full_id(infra_provider=False)
    status = statuses.get(full_id)
    if status is None:
        raise RuntimeError(f"Expected {full_id} in Omni, but it was not found")

    if acct.name not in forced and not status.is_expiring(now, acct.renew_before_hours):
        return []

    issued = omni.renew_account(acct.name, acct.ttl_hours)
    omni.list_statuses(sa_key_override=issued.secret)
    atomic_write_secret(acct.env_path, f"{ENV_KEY_NAME}={issued.secret}\n")
    return [f"renewed:{acct.name}"]


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Renew Sidero Omni service account keys and mTLS certificate.")
    parser.add_argument("--config", default="/etc/omni/key-rotator.json", help="Path to key-rotator JSON config.")
    parser.add_argument(
        "--force-renew",
        action="append",
        default=[],
        help="Force renewal of a named account or 'mtls'.",
    )
    return parser.parse_args()


def main() -> int:
    """Run one idempotent key synchronization and rotation cycle."""
    args = parse_args()
    cfg = Config.from_file(args.config)
    forced = set(args.force_renew)
    sa_key = read_env_sa_key(cfg.key_rotator.env_path)
    omni = OmniClient(cfg.omni, sa_key)
    identities = omni.list_identities()
    statuses = omni.list_statuses()
    now = datetime.now(timezone.utc)

    actions: list[str] = []
    with OpenBaoClient(cfg.openbao) as bao:
        actions.extend(renew_mtls_cert_if_needed(cfg, bao, forced))
        actions.extend(sync_infra_providers(cfg, omni, identities, now, forced))
        actions.extend(sync_managed_accounts(cfg, omni, bao, statuses, now, forced))
        actions.extend(renew_key_rotator_if_needed(cfg, omni, statuses, now, forced))

    print(json.dumps({"changed": bool(actions), "actions": actions}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
