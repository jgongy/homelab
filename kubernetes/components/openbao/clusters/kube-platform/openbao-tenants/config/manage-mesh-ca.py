#!/usr/bin/env python3
"""Initialize tenant SPIFFE Mesh Root CA and issue per-cluster Istio intermediate CAs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.request


class OpenBaoClient:
    """Minimal HTTPS JSON client for OpenBao with automatic token revocation."""

    def __init__(self, base_url: str, cafile: Path, namespace: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.ctx = ssl.create_default_context(cafile=str(cafile))
        self.namespace = namespace.strip("/")
        self.token: str | None = None

    def __enter__(self) -> OpenBaoClient:
        return self

    def __exit__(self, *_: object) -> None:
        if not self.token:
            return
        try:
            self.request("POST", "v1/auth/token/revoke-self", use_namespace=False)
        except Exception:
            pass
        self.token = None

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        use_namespace: bool = True,
        allow_404: bool = False,
    ) -> dict | None:
        headers = {"Accept": "application/json"}
        if use_namespace and self.namespace:
            headers["X-Vault-Namespace"] = self.namespace
        if self.token:
            headers["X-Vault-Token"] = self.token
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}/{path.lstrip('/')}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=30) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as err:
            if allow_404 and err.code == 404:
                return None
            body = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenBao {method} {path} returned HTTP {err.code}: {body}") from err

    def login_kubernetes(self, role: str, sa_token_path: Path) -> None:
        jwt = sa_token_path.read_text(encoding="utf-8").strip()
        resp = self.request(
            "POST",
            "v1/auth/kubernetes/login",
            {"role": role, "jwt": jwt},
            use_namespace=False,
        )
        assert resp and resp.get("auth", {}).get("client_token")
        self.token = resp["auth"]["client_token"]


def wait_ready(client: OpenBaoClient, attempts: int, interval: int) -> None:
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(f"{client.base_url}/v1/sys/health", method="GET")
            with urllib.request.urlopen(req, context=client.ctx, timeout=10) as resp:
                if resp.status == 200:
                    return
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(interval)


def init_root(client: OpenBaoClient, tenant: str, attempts: int, interval: int) -> None:
    for attempt in range(1, attempts + 1):
        try:
            issuers = client.request("LIST", "v1/pki-mesh/issuers", allow_404=True)
            keys = (issuers or {}).get("data", {}).get("keys") or []
            if keys:
                print(f"Tenant {tenant} SPIFFE Mesh Root CA already initialized ({len(keys)} issuer(s)).")
                return
            client.request(
                "POST",
                "v1/pki-mesh/root/generate/internal",
                {
                    "common_name": f"{tenant} SPIFFE Mesh Root CA",
                    "ttl": "87600h",
                    "key_type": "ec",
                    "key_bits": 384,
                    "max_path_length": 1,
                    "organization": "Homelab",
                    "ou": "Homelab Mesh",
                },
            )
            print(f"Initialized tenant {tenant} SPIFFE Mesh Root CA (pathlen:1).")
            return
        except RuntimeError:
            if attempt == attempts:
                raise
            time.sleep(interval)


def issue_cluster_ca(
    client: OpenBaoClient,
    tenant: str,
    cluster: str,
    renew_before_seconds: int,
    attempts: int,
    interval: int,
) -> None:
    kv_path = f"v1/apps/data/{cluster}/istio-cacerts"
    existing = client.request("GET", kv_path, allow_404=True)
    if existing:
        data = (existing.get("data") or {}).get("data") or {}
        expires_at = int(data.get("expires_at") or 0)
        if expires_at > int(time.time()) + renew_before_seconds and data.get("ca-cert.pem") and data.get("root-cert.pem"):
            print(f"Istio intermediate CA for {tenant}/{cluster} is valid until {expires_at}; skipping rotation.")
            return

    root_cert = ""
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            f"{client.base_url}/v1/pki-mesh/ca/pem",
            headers={"X-Vault-Namespace": client.namespace},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, context=client.ctx, timeout=15) as resp:
                root_cert = resp.read().decode("utf-8").strip()
            if "BEGIN CERTIFICATE" in root_cert:
                break
        except Exception:
            if attempt == attempts:
                raise
        time.sleep(interval)
    if "BEGIN CERTIFICATE" not in root_cert:
        raise RuntimeError(f"Tenant {tenant} pki-mesh root CA not available yet.")

    common_name = f"{cluster} Istio Intermediate CA"
    gen = client.request(
        "POST",
        "v1/pki-mesh/intermediate/generate/exported",
        {
            "common_name": common_name,
            "key_type": "ec",
            "key_bits": 384,
            "organization": "Homelab",
            "ou": "Homelab Mesh",
        },
    )
    assert gen and gen.get("data")
    csr = gen["data"]["csr"]
    ca_key = gen["data"]["private_key"].strip() + "\n"

    signed = client.request(
        "POST",
        "v1/pki-mesh/root/sign-intermediate",
        {
            "csr": csr,
            "common_name": common_name,
            "ttl": "8760h",
            "max_path_length": "0",
            "use_csr_values": "false",
            "format": "pem",
            "organization": "Homelab",
            "ou": "Homelab Mesh",
        },
    )
    assert signed and signed.get("data")
    ca_cert = signed["data"]["certificate"].strip() + "\n"
    expiration = int(signed["data"]["expiration"])
    root_pem = root_cert + "\n"
    cert_chain = ca_cert + root_pem

    client.request(
        "POST",
        kv_path,
        {
            "data": {
                "ca-cert.pem": ca_cert,
                "ca-key.pem": ca_key,
                "root-cert.pem": root_pem,
                "cert-chain.pem": cert_chain,
                "expires_at": str(expiration),
            }
        },
    )
    print(f"Issued pathlen:0 Istio intermediate CA for {tenant}/{cluster} (expires_at={expiration}).")


def main() -> None:
    mode = os.environ["MODE"].strip()
    tenant = os.environ["TENANT_NAME"].strip()
    addr = os.environ["INTERNAL_OPENBAO_ADDR"].strip()
    role = os.environ["KUBERNETES_AUTH_ROLE"].strip()
    cafile = Path(os.environ["INTERNAL_CACERT_PATH"])
    sa_token = Path(os.environ["SA_TOKEN_PATH"])
    attempts = int(os.environ.get("READY_ATTEMPTS", "60"))
    interval = int(os.environ.get("READY_INTERVAL_SECONDS", "5"))

    with OpenBaoClient(addr, cafile, tenant) as client:
        wait_ready(client, attempts, interval)
        client.login_kubernetes(role, sa_token)
        if mode == "init-root":
            init_root(client, tenant, attempts, interval)
        elif mode == "issue-cluster-ca":
            cluster = os.environ["CLUSTER_NAME"].strip()
            renew_before = int(os.environ.get("RENEW_BEFORE_SECONDS", "7776000"))
            issue_cluster_ca(client, tenant, cluster, renew_before, attempts, interval)
        else:
            raise RuntimeError(f"Unsupported MODE: {mode}")


if __name__ == "__main__":
    main()
