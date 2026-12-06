#!/usr/bin/env python3
"""Sync a tenant cluster ServiceAccount public key and issuer to kube-platform OpenBao JWT auth."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.request


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from environment variables."""

    openbao_addr: str
    openbao_namespace: str
    openbao_role: str
    auth_mount: str
    bound_issuer: str
    sa_pub_path: Path
    openbao_ca_path: Path
    kube_sa_token_path: Path
    ready_attempts: int
    ready_interval_seconds: int

    @classmethod
    def from_env(cls) -> Config:
        """Load runtime configuration from container environment."""
        return cls(
            openbao_addr=require_env("OPENBAO_ADDR").rstrip("/"),
            openbao_namespace=os.environ.get("OPENBAO_NAMESPACE", "").strip(),
            openbao_role=require_env("OPENBAO_ROLE"),
            auth_mount=require_env("AUTH_MOUNT").strip("/"),
            bound_issuer=require_env("BOUND_ISSUER"),
            sa_pub_path=Path(require_env("SA_PUB_PATH")),
            openbao_ca_path=Path(require_env("OPENBAO_CA_PATH")),
            kube_sa_token_path=Path(require_env("KUBE_SA_TOKEN_PATH")),
            ready_attempts=int(require_env("READY_ATTEMPTS")),
            ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
        )


class OpenBaoClient:
    """Minimal HTTPS JSON client for OpenBao with automatic token revocation."""

    def __init__(self, base_url: str, ca_path: Path, namespace: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.ctx = ssl.create_default_context(cafile=str(ca_path))
        clean_ns = namespace.strip("/") if namespace else ""
        self.namespace = clean_ns or None
        self.token: str | None = None

    def __enter__(self) -> OpenBaoClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.revoke()

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        allow_404: bool = False,
        use_namespace: bool = True,
    ) -> dict | None:
        """Send an HTTPS JSON request to OpenBao and return decoded JSON or None on 204/404."""
        headers = {"Accept": "application/json"}
        if use_namespace and self.namespace:
            headers["X-Vault-Namespace"] = self.namespace
        data: bytes | None = None
        if self.token:
            headers["X-Vault-Token"] = self.token
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        url = f"{self.base_url}/{path.lstrip('/')}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=20) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return None
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenBao {method} {path} failed ({exc.code}): {body}") from exc

    def login_kubernetes(self, role: str, jwt: str) -> None:
        """Authenticate using OpenBao Kubernetes auth and store the client token."""
        resp = self.request("POST", "/v1/auth/kubernetes/login", {"role": role, "jwt": jwt}, use_namespace=False) or {}
        self.token = (resp.get("auth") or {}).get("client_token") or None
        if not self.token:
            raise RuntimeError("OpenBao auth/kubernetes/login did not return a client token")

    def revoke(self) -> None:
        """Best-effort self-revocation of the current OpenBao token."""
        if not self.token:
            return
        try:
            self.request("POST", "/v1/auth/token/revoke-self", use_namespace=False)
        except Exception:
            pass
        finally:
            self.token = None


def main() -> int:
    """Reconcile OpenBao JWT auth config with the tenant ServiceAccount public key."""
    cfg = Config.from_env()
    sa_pub_pem = cfg.sa_pub_path.read_text(encoding="utf-8").strip()
    if "BEGIN PUBLIC KEY" not in sa_pub_pem:
        raise RuntimeError(f"Invalid public key PEM at {cfg.sa_pub_path}")

    desired = {
        "jwt_validation_pubkeys": [sa_pub_pem],
        "bound_issuer": cfg.bound_issuer,
    }

    last_error = "not attempted"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            with OpenBaoClient(cfg.openbao_addr, cfg.openbao_ca_path, cfg.openbao_namespace or None) as bao:
                jwt = cfg.kube_sa_token_path.read_text(encoding="utf-8").strip()
                bao.login_kubernetes(cfg.openbao_role, jwt)

                current_resp = bao.request("GET", f"/v1/auth/{cfg.auth_mount}/config", allow_404=True)
                current = (current_resp or {}).get("data") or {}
                if (
                    current.get("jwt_validation_pubkeys") == desired["jwt_validation_pubkeys"]
                    and current.get("bound_issuer") == desired["bound_issuer"]
                ):
                    print(f"OpenBao auth/{cfg.auth_mount}/config already up to date", flush=True)
                    return 0

                bao.request("POST", f"/v1/auth/{cfg.auth_mount}/config", desired)
                print(f"Updated OpenBao auth/{cfg.auth_mount}/config on attempt {attempt}", flush=True)
                return 0
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)
            print(f"Waiting to sync OpenBao auth/{cfg.auth_mount}/config (attempt {attempt}/{cfg.ready_attempts}): {last_error}", flush=True)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Timed out syncing OpenBao auth/{cfg.auth_mount}/config: {last_error}")


if __name__ == "__main__":
    raise SystemExit(main())
