#!/usr/bin/env python3
"""Run omnictl authenticated with a short-lived service account key from OpenBao."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Iterator
import urllib.request

DEFAULT_OPENBAO_ADDR = "https://openbao.internal.jackie.gg"
DEFAULT_KV_MOUNT = "infra"
DEFAULT_SA_PREFIX = "omni/sa"
DEFAULT_SA_NAME = "ansible"


def bao_request(base_url: str, method: str, path: str, *, token: str | None = None, payload: dict | None = None) -> dict:
    """Send an HTTPS JSON request to OpenBao and return decoded response data."""
    headers = {"Accept": "application/json"}
    data: bytes | None = None
    if token:
        headers["X-Vault-Token"] = token
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    url = f"{base_url.rstrip('/')}/{path.lstrip('/')}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def login_approle(base_url: str, role_id: str, secret_id: str) -> str:
    """Authenticate to OpenBao AppRole and return the temporary client token."""
    resp = bao_request(
        base_url,
        "POST",
        "/v1/auth/approle/login",
        payload={"role_id": role_id, "secret_id": secret_id},
    )
    token = (resp.get("auth") or {}).get("client_token", "")
    if not token:
        raise RuntimeError("OpenBao auth/approle/login did not return client_token")
    return token


@contextmanager
def openbao_token(base_url: str) -> Iterator[str]:
    """Resolve VAULT_TOKEN, explicit AppRole env vars, or SOPS cluster_approle fallback."""
    if env_token := os.environ.get("VAULT_TOKEN"):
        yield env_token
        return

    role_id = os.environ.get("OMNI_OPENBAO_ROLE_ID", "")
    secret_id = os.environ.get("OMNI_OPENBAO_SECRET_ID", "")
    if not (role_id and secret_id):
        default_approle = Path(__file__).resolve().parents[2] / "openbao" / "secrets" / "cluster_approle.sops.yaml"
        approle_file = os.environ.get("OMNI_OPENBAO_APPROLE_FILE", str(default_approle))
        decrypted = subprocess.check_output(["sops", "-d", "--output-type", "json", approle_file], text=True)
        creds = json.loads(decrypted)
        role_id, secret_id = creds["role_id"], creds["secret_id"]

    token = login_approle(base_url, role_id, secret_id)
    try:
        yield token
    finally:
        try:
            bao_request(base_url, "POST", "/v1/auth/token/revoke-self", token=token)
        except Exception:
            pass


def main() -> int:
    """Fetch Omni service account key from OpenBao, revoke OpenBao token, and exec omnictl."""
    openbao_addr = os.environ.get("OPENBAO_ADDR", DEFAULT_OPENBAO_ADDR)
    kv_mount = os.environ.get("OPENBAO_KV_MOUNT", DEFAULT_KV_MOUNT)
    sa_prefix = os.environ.get("OPENBAO_SA_PREFIX", DEFAULT_SA_PREFIX).strip("/")
    sa_name = os.environ.get("OMNI_SA_NAME", DEFAULT_SA_NAME)

    with openbao_token(openbao_addr) as token:
        secret = bao_request(openbao_addr, "GET", f"/v1/{kv_mount}/data/{sa_prefix}/{sa_name}", token=token)

    data = (secret.get("data") or {}).get("data") or {}
    env = os.environ.copy()
    env["OMNI_ENDPOINT"] = data["endpoint"]
    env["OMNI_SERVICE_ACCOUNT_KEY"] = data["service_account_key"]

    os.execvpe("omnictl", ["omnictl", *sys.argv[1:]], env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
