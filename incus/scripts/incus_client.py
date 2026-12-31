#!/usr/bin/env python3
"""Shared Incus mTLS API and CLI helper functions."""

from __future__ import annotations

import ipaddress
import json
import os
import pathlib
import ssl
import subprocess
import urllib.error
import urllib.request
from typing import Any

INCUS_ROOT = pathlib.Path(__file__).resolve().parent.parent


def find_incus_client_certs() -> tuple[pathlib.Path, pathlib.Path]:
    """Return the local Incus CLI TLS client certificate and private key paths."""
    candidates: list[pathlib.Path] = []
    if env_dir := os.environ.get("INCUS_CONF", "").strip():
        candidates.append(pathlib.Path(env_dir).expanduser())
    candidates.extend(
        [
            pathlib.Path("~/Library/Application Support/incus").expanduser(),
            pathlib.Path("~/.config/incus").expanduser(),
        ]
    )
    for directory in candidates:
        cert = directory / "client.crt"
        key = directory / "client.key"
        if cert.is_file() and key.is_file():
            return cert, key
    raise RuntimeError(
        "Incus client TLS credentials (client.crt/client.key) not found in "
        "$INCUS_CONF, ~/Library/Application Support/incus, or ~/.config/incus."
    )


def build_mtls_context() -> ssl.SSLContext:
    """Build an SSLContext authenticating with the Incus CLI client certificate."""
    cert, key = find_incus_client_certs()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # IncusOS uses self-signed node/cluster TLS certificates trusted per cluster.
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
    return ctx


def incus_api(
    ctx: ssl.SSLContext,
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Execute an mTLS JSON request against an Incus endpoint."""
    url = f"{base_url.rstrip('/')}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace").strip()
        raise RuntimeError(f"{method} {url} failed ({exc.code}): {body or exc.reason}") from exc


def run_incus(*args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    """Run an incus CLI command and raise on failure."""
    return subprocess.run(
        ["incus", *args],
        text=True,
        capture_output=capture,
        check=True,
    )


def remote_url(remote: str) -> str | None:
    """Return the configured base URL for an Incus CLI remote, if present."""
    proc = run_incus("remote", "list", "--format", "json", capture=True)
    remotes = json.loads(proc.stdout)
    entry = remotes.get(remote)
    if not isinstance(entry, dict):
        return None
    if last := str(entry.get("LastWorkingAddr") or "").strip():
        return last
    addrs = entry.get("Addrs") or []
    return str(addrs[0]).strip() if addrs else None


def normalize_address(raw: str, default_port: int = 8443) -> str:
    """Normalize a host/URL string to host:port form."""
    addr = raw.strip()
    for prefix in ("https://", "http://"):
        if addr.startswith(prefix):
            addr = addr[len(prefix) :]
            break
    addr = addr.rstrip("/")
    if not addr:
        raise ValueError("Empty Incus address.")
    if addr.startswith("["):
        return addr if "]:" in addr else f"{addr}:{default_port}"
    try:
        ip_obj = ipaddress.ip_address(addr)
        if ip_obj.version == 6:
            return f"[{addr}]:{default_port}"
        return f"{addr}:{default_port}"
    except ValueError:
        pass
    return addr if ":" in addr else f"{addr}:{default_port}"
