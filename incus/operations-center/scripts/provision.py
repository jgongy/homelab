#!/usr/bin/env python3
"""Provision bare-metal IncusOS hosts via Operations Center tokens and server APIs."""

from __future__ import annotations

import argparse
import gzip
import ipaddress
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from typing import Any

OC_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OC_ROOT.parent / "scripts"))
sys.path.insert(0, str(OC_ROOT / "scripts"))

from incus_client import INCUS_ROOT, build_mtls_context, find_incus_client_certs, incus_api, normalize_address  # noqa: E402
from install import GZIP_MAGIC_BYTES, encrypt_recovery_keys, poll_until  # noqa: E402

DEFAULT_OC_ADDR = "[fd0d:5283:9200:1000::254]:8443"
DEFAULT_SEED = str(OC_ROOT / "seeds" / "bare-metal-nvme.yaml")
DEFAULT_OUT = str(pathlib.Path(tempfile.gettempdir()) / "incusos-oc-bare-metal-nvme.img")


def oc_cli(path: str | None) -> str:
    """Resolve operations-center CLI path."""
    if path:
        candidate = pathlib.Path(path).expanduser()
        if not candidate.is_file():
            raise RuntimeError(f"Operations Center CLI not found at {candidate}.")
        return str(candidate)
    if resolved := shutil.which("operations-center"):
        return resolved
    fallback = pathlib.Path("~/.local/bin/operations-center").expanduser()
    if fallback.is_file():
        return str(fallback)
    raise RuntimeError("operations-center CLI not found in PATH or ~/.local/bin/operations-center.")


def _oc_json(cli: str, *args: str) -> Any:
    """Run an operations-center CLI command with --format json and parse stdout."""
    proc = subprocess.run([cli, *args, "--format", "json"], text=True, capture_output=True, check=True)
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def _strip_host(raw: str) -> str:
    """Extract the bare IP or hostname from a host, IP, or URL string."""
    addr = raw.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    if addr.startswith("[") and "]" in addr:
        return addr[1 : addr.index("]")]
    try:
        return str(ipaddress.ip_address(addr))
    except ValueError:
        return addr.split(":", 1)[0]


def mgmt_ips(net_path: pathlib.Path) -> list[str]:
    """Extract management host IP strings under vlans in network.yaml, IPv6 first."""
    vlans_block = net_path.read_text().split("\nvlans:\n", 1)[-1]
    ipv6: list[str] = []
    ipv4: list[str] = []
    for line in vlans_block.splitlines():
        if line and not line[0].isspace():
            break
        item = line.strip()
        if item.startswith("- "):
            try:
                addr = ipaddress.ip_interface(item[2:].strip().strip("'\""))
            except ValueError:
                continue
            if isinstance(addr, ipaddress.IPv6Interface):
                ipv6.append(str(addr.ip))
            elif isinstance(addr, ipaddress.IPv4Interface):
                ipv4.append(str(addr.ip))
    if result := [*ipv6, *ipv4]:
        return result
    raise RuntimeError(f"No management address found under vlans in {net_path}")


def cmd_image(args: argparse.Namespace) -> int:
    """Sync trusted client cert, reuse/create a provisioning token, and download raw image."""
    cli = oc_cli(args.cli_path)
    seed, out = pathlib.Path(args.seed).expanduser().resolve(), pathlib.Path(args.output).expanduser().resolve()
    base_url = f"https://{normalize_address(args.address)}"
    ctx = build_mtls_context()

    cert_pem = find_incus_client_certs()[0].read_text()
    sec = incus_api(ctx, base_url, "/1.0/system/security").get("metadata") or {}
    certs = list(sec.get("trusted_tls_client_certificates") or [])
    if cert_pem.strip() not in {c.strip() for c in certs}:
        sec["trusted_tls_client_certificates"] = [*certs, cert_pem]
        incus_api(ctx, base_url, "/1.0/system/security", method="PUT", payload=sec)

    tokens = lambda: _oc_json(cli, "provisioning", "token", "list") or []  # noqa: E731
    tok = next((t for t in tokens() if t.get("description") == args.token_description and (t.get("uses_remaining") or 0) >= 1), None)
    if tok is None:
        subprocess.run([cli, "provisioning", "token", "add", "--uses", str(args.uses), "--description", args.token_description], check=True)
        tok = next((t for t in tokens() if t.get("description") == args.token_description), None)
        if tok is None:
            raise RuntimeError(f"Token '{args.token_description}' not found after creation.")

    with tempfile.TemporaryDirectory(prefix="oc-img-") as tmp_dir:
        os.chmod(tmp_dir, 0o700)
        tmp_img = pathlib.Path(tmp_dir) / "raw.download"
        subprocess.run([cli, "provisioning", "token", "get-image", str(tok["uuid"]), str(tmp_img), str(seed), "--type", "raw", "--architecture", "x86_64", "--application", "incus"], check=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        if tmp_img.open("rb").read(len(GZIP_MAGIC_BYTES)) == GZIP_MAGIC_BYTES:
            with gzip.open(tmp_img, "rb") as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
        else:
            shutil.move(str(tmp_img), str(out))

    print(f"Prepared bare-metal image at {out} ({out.stat().st_size / (1024 * 1024):.1f} MiB).")
    return 0


def cmd_configure(args: argparse.Namespace) -> int:
    """Rename an onboarded server, apply its network.yaml via OC, confirm, and save recovery keys."""
    cli = oc_cli(args.cli_path)
    net_path = OC_ROOT / "servers" / args.host / "network.yaml"
    servers = _oc_json(cli, "provisioning", "server", "list") or []
    configured = {p.name for p in (OC_ROOT / "servers").iterdir() if p.is_dir()} if (OC_ROOT / "servers").is_dir() else set()
    server = args.server or (args.host if any(s.get("name") == args.host for s in servers) else None)
    if not server:
        cands = [s["name"] for s in servers if s.get("server_type") != "operations-center" and s.get("name") not in configured]
        if len(cands) != 1:
            raise RuntimeError(f"Expected 1 unconfigured onboarded server, found {cands}; pass --server.")
        server = cands[0]

    if server != args.host:
        subprocess.run([cli, "provisioning", "server", "rename", server, args.host], check=True)

    body = [f"  {l}" for l in net_path.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#") and not l.startswith("version:")]
    edit_yaml = "config:\n  confirmation_timeout: 5m\n" + "\n".join(body) + "\n"
    transport_tokens = ("eof", "reset", "timeout", "deadline", "broken pipe", "refused", "closed", "unreachable", "context canceled")
    try:
        proc = subprocess.run(
            [cli, "provisioning", "server", "system", "network", "edit", args.host],
            input=edit_yaml,
            text=True,
            capture_output=True,
            timeout=45,
            check=False,
        )
        if proc.returncode != 0:
            err_text = (proc.stderr or proc.stdout or "").strip()
            if not any(tok in err_text.lower() for tok in transport_tokens):
                raise RuntimeError(f"Network edit failed ({proc.returncode}): {err_text}")
            print(f"Network edit connection dropped during IP switch ({err_text}); polling Operations Center for updated connection_url...")
    except subprocess.TimeoutExpired:
        print("Network edit timed out waiting on old IP; polling Operations Center for updated connection_url...")

    expected_ips = {_strip_host(args.address)} if args.address else set(mgmt_ips(net_path))

    def _re_registered() -> str | None:
        conn_url = (_oc_json(cli, "provisioning", "server", "show", args.host) or {}).get("connection_url") or ""
        return conn_url if (urllib.parse.urlsplit(conn_url).hostname or "") in expected_ips else None

    conn_url = poll_until(args.wait_timeout, f"{args.host} connection_url in {sorted(expected_ips)}", _re_registered)

    def _confirm_network() -> bool:
        res = subprocess.run(
            [cli, "provisioning", "server", "os", "system", "network", "confirm", f"{args.host}:"],
            text=True,
            capture_output=True,
            check=False,
        )
        if res.returncode == 0 or "no network configuration is pending" in (res.stderr or "").lower():
            return True
        raise RuntimeError((res.stderr or res.stdout or f"exit {res.returncode}").strip())

    poll_until(60, f"network confirm on {args.host}", _confirm_network)
    print(f"Confirmed VLAN 99 network configuration on {args.host} ({conn_url}).")

    recovery_path = INCUS_ROOT / "recovery" / f"{args.host}.sops.yaml"
    sec_meta = _oc_json(cli, "provisioning", "server", "os", "system", "security", "show", f"{args.host}:") or {}
    if not ((sec_meta.get("state") or {}).get("encryption_recovery_keys_retrieved") is True and recovery_path.is_file()):
        encrypt_recovery_keys(sec_meta, args.host, recovery_path)
        subprocess.run([cli, "provisioning", "server", "os", "system", "security", "retrieved", f"{args.host}:"], text=True, capture_output=True, check=True)

    post_state = (_oc_json(cli, "provisioning", "server", "os", "system", "security", "show", f"{args.host}:") or {}).get("state") or {}
    if post_state.get("encryption_recovery_keys_retrieved") is not True:
        raise RuntimeError(f"Host {args.host} did not report encryption_recovery_keys_retrieved=true after retrieved.")
    if post_state.get("secure_boot_enabled") is not True or post_state.get("tpm_status") != "ok" or post_state.get("system_state_is_trusted") is not True:
        raise RuntimeError(
            f"Host {args.host} security state is not fully trusted: "
            f"secure_boot_enabled={post_state.get('secure_boot_enabled')}, "
            f"tpm_status={post_state.get('tpm_status')}, "
            f"system_state_is_trusted={post_state.get('system_state_is_trusted')}."
        )
    print(
        f"Verified {args.host} security state "
        f"(encryption_recovery_keys_retrieved=True, secure_boot_enabled=True, tpm_status=ok, system_state_is_trusted=True)."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch provisioning subcommands."""
    parser = argparse.ArgumentParser(description="Provision bare-metal IncusOS servers via Operations Center.")
    sub = parser.add_subparsers(dest="command", required=True)
    p_img = sub.add_parser("image")
    p_img.add_argument("--address", default=DEFAULT_OC_ADDR)
    p_img.add_argument("--cli-path", default=None)
    p_img.add_argument("--seed", default=DEFAULT_SEED)
    p_img.add_argument("--output", default=DEFAULT_OUT)
    p_img.add_argument("--token-description", default="homelab-bare-metal")
    p_img.add_argument("--uses", type=int, default=10)

    p_cfg = sub.add_parser("configure")
    p_cfg.add_argument("--host", required=True)
    p_cfg.add_argument("--server", default=None)
    p_cfg.add_argument("--address", default=None)
    p_cfg.add_argument("--cli-path", default=None)
    p_cfg.add_argument("--wait-timeout", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        return {"image": cmd_image, "configure": cmd_configure}[args.command](args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
