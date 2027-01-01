#!/usr/bin/env python3
"""Mint and seed OpenBao AppRole credentials for External Secrets Operator into Kubernetes."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
from typing import Iterator
import urllib.request

DEFAULT_OPENBAO_ADDR = "https://openbao.internal.jackie.gg"
DEFAULT_APPROLE_MOUNT = "approle"
DEFAULT_CLUSTER = "kube-platform"
DEFAULT_APPROLE_FILE = Path(__file__).resolve().parents[2] / "openbao" / "secrets" / "cluster_approle.sops.yaml"


@dataclass(frozen=True)
class AppRoleTarget:
    """Mapping between an OpenBao AppRole name suffix and destination Kubernetes Secret."""

    role_suffix: str
    namespace: str
    secret_name: str


@dataclass(frozen=True)
class AppRoleCredentials:
    """AppRole role_id and freshly minted secret_id."""

    role_id: str
    secret_id: str


TARGETS = (
    AppRoleTarget(role_suffix="eso-rotator", namespace="external-secrets", secret_name="openbao-approle-rotator"),
    AppRoleTarget(role_suffix="proxmox-ccm", namespace="external-secrets", secret_name="openbao-approle-proxmox-ccm"),
    AppRoleTarget(role_suffix="proxmox-csi", namespace="external-secrets", secret_name="openbao-approle-proxmox-csi"),
    AppRoleTarget(role_suffix="openbao-autounseal", namespace="external-secrets", secret_name="openbao-approle-openbao-autounseal"),
    AppRoleTarget(role_suffix="openbao-tls", namespace="external-secrets", secret_name="openbao-approle-openbao-tls"),
    AppRoleTarget(role_suffix="openbao-ca-signer", namespace="external-secrets", secret_name="openbao-approle-openbao-ca-signer"),
    AppRoleTarget(role_suffix="gateway-tls", namespace="external-secrets", secret_name="openbao-approle-gateway-tls"),
    AppRoleTarget(role_suffix="capi-proxmox", namespace="external-secrets", secret_name="openbao-approle-capi-proxmox"),
    AppRoleTarget(
        role_suffix="tenant-internal-proxmox",
        namespace="external-secrets",
        secret_name="openbao-approle-tenant-internal-proxmox",
    ),
    AppRoleTarget(
        role_suffix="tenant-dmz-proxmox",
        namespace="external-secrets",
        secret_name="openbao-approle-tenant-dmz-proxmox",
    ),
    AppRoleTarget(
        role_suffix="openbao-tenants-ca-signer",
        namespace="external-secrets",
        secret_name="openbao-approle-openbao-tenants-ca-signer",
    ),
    AppRoleTarget(
        role_suffix="kamaji-oci-tailscale",
        namespace="external-secrets",
        secret_name="openbao-approle-kamaji-oci-tailscale",
    ),
    AppRoleTarget(
        role_suffix="kube-oci-bootstrap",
        namespace="external-secrets",
        secret_name="openbao-approle-kube-oci-bootstrap",
    ),
    AppRoleTarget(
        role_suffix="oci-apps-tls",
        namespace="external-secrets",
        secret_name="openbao-approle-oci-apps-tls",
    ),
    AppRoleTarget(
        role_suffix="authentik-infra-oidc",
        namespace="external-secrets",
        secret_name="openbao-approle-authentik-infra-oidc",
    ),
)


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

    role_id = os.environ.get("OPENBAO_ROLE_ID", "")
    secret_id = os.environ.get("OPENBAO_SECRET_ID", "")
    if not (role_id and secret_id):
        approle_file = os.environ.get("OPENBAO_APPROLE_FILE", str(DEFAULT_APPROLE_FILE))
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


def mint_approle_credentials(openbao_addr: str, mount: str, token: str, role_name: str) -> AppRoleCredentials:
    """Read an AppRole role_id and mint a fresh secret_id."""
    role_resp = bao_request(openbao_addr, "GET", f"/v1/auth/{mount}/role/{role_name}/role-id", token=token)
    role_id = ((role_resp.get("data") or {}).get("role_id")) or ""
    secret_resp = bao_request(openbao_addr, "POST", f"/v1/auth/{mount}/role/{role_name}/secret-id", token=token, payload={})
    secret_id = ((secret_resp.get("data") or {}).get("secret_id")) or ""
    if not role_id or not secret_id:
        raise RuntimeError(f"Failed to read role_id or mint secret_id for auth/{mount}/role/{role_name}")
    return AppRoleCredentials(role_id=role_id, secret_id=secret_id)


def build_manifests(resolved: list[tuple[AppRoleTarget, AppRoleCredentials]]) -> dict:
    """Build a Kubernetes List containing the external-secrets namespace and AppRole Secrets."""
    items: list[dict] = [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "external-secrets"}},
    ]
    for target, creds in resolved:
        items.append(
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": {
                    "name": target.secret_name,
                    "namespace": target.namespace,
                },
                "type": "Opaque",
                "stringData": {
                    "role_id": creds.role_id,
                    "secret_id": creds.secret_id,
                },
            }
        )
    return {"apiVersion": "v1", "kind": "List", "items": items}


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cluster", default=DEFAULT_CLUSTER, help="Cluster prefix for OpenBao AppRole names")
    parser.add_argument(
        "--openbao-addr",
        default=os.environ.get("OPENBAO_ADDR", DEFAULT_OPENBAO_ADDR),
        help="OpenBao base URL",
    )
    parser.add_argument("--approle-mount", default=DEFAULT_APPROLE_MOUNT, help="OpenBao AppRole auth mount path")
    parser.add_argument("--kubeconfig", default=None, help="Path to kubeconfig file (defaults to KUBECONFIG env)")
    return parser.parse_args()


def main() -> int:
    """Mint OpenBao AppRole credentials and apply them to Kubernetes."""
    args = parse_args()
    with openbao_token(args.openbao_addr) as token:
        resolved = [
            (
                target,
                mint_approle_credentials(
                    args.openbao_addr,
                    args.approle_mount,
                    token,
                    f"{args.cluster}-{target.role_suffix}",
                ),
            )
            for target in TARGETS
        ]

    manifest_json = json.dumps(build_manifests(resolved))
    cmd = ["kubectl"]
    if args.kubeconfig:
        cmd.extend(["--kubeconfig", args.kubeconfig])
    cmd.extend(["apply", "-f", "-"])

    subprocess.run(cmd, input=manifest_json, text=True, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
