#!/usr/bin/env python3
"""Seed the SOPS-encrypted *arr egress proxy allowlist into Tenant OpenBao."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import time
from typing import Iterator

DEFAULT_SECRET_FILE = Path(__file__).resolve().parents[1] / "secrets" / "media-egress-proxy-allowlist.sops.yaml"
DEFAULT_OPENBAO_HOST = "openbao.openbao-tenants.svc.cluster.local"
DEFAULT_OPENBAO_PATH = "/v1/kube-dmz/apps/data/media-egress-proxy/allowlist"


class LocalPortHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection connecting to loopback port-forward while verifying target SNI/SAN."""

    def __init__(self, target_host: str, local_port: int, *, context: ssl.SSLContext, timeout: float = 30.0) -> None:
        super().__init__(target_host, port=local_port, context=context, timeout=timeout)
        self._local_port = local_port

    def connect(self) -> None:
        sock = socket.create_connection(("127.0.0.1", self._local_port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def bao_request(
    target_host: str,
    local_port: int,
    ca_file: Path,
    method: str,
    path: str,
    *,
    token: str | None = None,
    payload: dict | None = None,
) -> dict:
    """Send an HTTPS JSON request to Tenant OpenBao over loopback port-forward."""
    ctx = ssl.create_default_context(cafile=str(ca_file))
    headers = {"Accept": "application/json", "Host": f"{target_host}:8200"}
    body: str | None = None
    if token:
        headers["X-Vault-Token"] = token
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload)

    conn = LocalPortHTTPSConnection(target_host, local_port, context=ctx)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace").strip()
        if resp.status >= 400:
            raise RuntimeError(f"OpenBao {method} {path} failed ({resp.status}): {raw}")
        return json.loads(raw) if raw else {}
    finally:
        conn.close()


def kubectl_base_cmd(kubeconfig: str | None) -> list[str]:
    """Return base kubectl argv with optional explicit kubeconfig."""
    cmd = ["kubectl"]
    if kubeconfig:
        cmd.extend(["--kubeconfig", kubeconfig])
    return cmd


def load_allowlist_domains(secret_file: Path) -> list[str]:
    """Decrypt the SOPS YAML allowlist and validate its domain strings."""
    decrypted = subprocess.check_output(["sops", "-d", "--output-type", "json", str(secret_file)], text=True)
    data = json.loads(decrypted)
    domains = data.get("domains")
    if not isinstance(domains, list) or not domains or not all(isinstance(item, str) and item for item in domains):
        raise RuntimeError(f"Invalid or empty 'domains' list in {secret_file}")
    return domains


def free_loopback_port() -> int:
    """Allocate an ephemeral loopback TCP port for kubectl port-forward."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def openbao_port_forward(kubeconfig: str | None) -> Iterator[tuple[int, Path]]:
    """Port-forward openbao-tenants/svc/openbao:8200 and materialize its CA bundle."""
    base = kubectl_base_cmd(kubeconfig)
    ca_b64 = subprocess.check_output(
        [*base, "-n", "openbao-tenants", "get", "secret", "openbao-tls", "-o", "jsonpath={.data.ca\\.crt}"],
        text=True,
    ).strip()
    if not ca_b64:
        raise RuntimeError("Missing ca.crt in openbao-tenants/secret/openbao-tls")

    local_port = free_loopback_port()
    with tempfile.NamedTemporaryFile("wb", suffix=".crt", delete=False) as tmp_ca:
        tmp_ca.write(base64.b64decode(ca_b64))
        ca_path = Path(tmp_ca.name)

    pf = subprocess.Popen(
        [*base, "-n", "openbao-tenants", "port-forward", "--address", "127.0.0.1", "svc/openbao", f"{local_port}:8200"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if pf.poll() is not None:
                stderr = pf.stderr.read() if pf.stderr else ""
                raise RuntimeError(f"kubectl port-forward exited early: {stderr}")
            try:
                with socket.create_connection(("127.0.0.1", local_port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Timed out waiting for openbao-tenants port-forward")

        yield local_port, ca_path
    finally:
        pf.terminate()
        try:
            pf.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pf.kill()
        ca_path.unlink(missing_ok=True)


@contextmanager
def openbao_tenants_token(local_port: int, ca_file: Path, kubeconfig: str | None) -> Iterator[str]:
    """Resolve VAULT_TOKEN or mint a short-lived Kubernetes ServiceAccount JWT."""
    if env_token := os.environ.get("VAULT_TOKEN"):
        yield env_token
        return

    base = kubectl_base_cmd(kubeconfig)
    jwt = subprocess.check_output(
        [*base, "-n", "openbao-tenants", "create", "token", "vault-config-operator", "--duration=10m"],
        text=True,
    ).strip()
    if not jwt:
        raise RuntimeError("Failed to mint ServiceAccount token for openbao-tenants/vault-config-operator")

    resp = bao_request(
        DEFAULT_OPENBAO_HOST,
        local_port,
        ca_file,
        "POST",
        "/v1/auth/kubernetes/login",
        payload={"role": "vault-config-operator", "jwt": jwt},
    )
    token = (resp.get("auth") or {}).get("client_token", "")
    if not token:
        raise RuntimeError("Tenant OpenBao auth/kubernetes/login did not return client_token")

    try:
        yield token
    finally:
        try:
            bao_request(DEFAULT_OPENBAO_HOST, local_port, ca_file, "POST", "/v1/auth/token/revoke-self", token=token)
        except Exception:
            pass


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--secret-file",
        type=Path,
        default=Path(os.environ.get("ALLOWLIST_SOPS_FILE", str(DEFAULT_SECRET_FILE))),
        help="Path to the SOPS-encrypted allowlist YAML file",
    )
    parser.add_argument(
        "--openbao-path",
        default=DEFAULT_OPENBAO_PATH,
        help="Tenant OpenBao KV v2 API path for the allowlist secret",
    )
    parser.add_argument("--kubeconfig", default=None, help="Path to kube-platform kubeconfig (defaults to KUBECONFIG env)")
    return parser.parse_args()


def main() -> int:
    """Decrypt the SOPS allowlist and seed it into Tenant OpenBao."""
    args = parse_args()
    domains = load_allowlist_domains(args.secret_file)
    with openbao_port_forward(args.kubeconfig) as (local_port, ca_file):
        with openbao_tenants_token(local_port, ca_file, args.kubeconfig) as token:
            bao_request(
                DEFAULT_OPENBAO_HOST,
                local_port,
                ca_file,
                "POST",
                args.openbao_path,
                token=token,
                payload={"data": {"domains": json.dumps(domains)}},
            )
    print(f"Seeded {len(domains)} domains into Tenant OpenBao ({args.openbao_path})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
