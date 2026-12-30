#!/usr/bin/env python3
"""Initialize and join IncusOS cluster members over the Incus HTTPS mTLS API."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import pathlib
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any

INCUS_ROOT = pathlib.Path(__file__).resolve().parent.parent
SEEDS_DIR = INCUS_ROOT / "seeds"
SYSTEM_VOLUMES = ("backups", "images", "logs")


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
    # IncusOS uses self-signed node/cluster TLS certificates trusted per remote/seed.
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


def seed_management_address(host: str, port: int = 8443) -> str:
    """Extract the first management IPv4 address from incus/seeds/<host>/network.yaml."""
    seed_path = SEEDS_DIR / host / "network.yaml"
    if not seed_path.is_file():
        raise RuntimeError(f"Seed network file not found for host '{host}': {seed_path}")

    in_vlans = False
    addr_indent: int | None = None
    for raw_line in seed_path.read_text().splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent == 0:
            in_vlans = stripped == "vlans:"
            addr_indent = None
            continue
        if not in_vlans:
            continue
        if stripped == "addresses:":
            addr_indent = indent
            continue
        if addr_indent is not None:
            if indent <= addr_indent or not stripped.startswith("- "):
                addr_indent = None
                continue
            candidate = stripped[2:].strip().strip("'\"")
            try:
                iface = ipaddress.ip_interface(candidate)
            except ValueError:
                continue
            if isinstance(iface, ipaddress.IPv4Interface):
                return f"{iface.ip}:{port}"

    raise RuntimeError(f"No IPv4 management address found under vlans.addresses in {seed_path}")


def ensure_system_volumes(cluster_remote: str, member: str, pool: str) -> None:
    """Create and configure backups, images, and logs custom volumes on a cluster member."""
    for vol in SYSTEM_VOLUMES:
        probe = subprocess.run(
            ["incus", "storage", "volume", "show", f"{cluster_remote}:{pool}", vol, "--target", member],
            text=True,
            capture_output=True,
            check=False,
        )
        if probe.returncode != 0:
            run_incus("storage", "volume", "create", f"{cluster_remote}:{pool}", vol, "--target", member)
        run_incus("config", "set", f"{cluster_remote}:", f"storage.{vol}_volume={pool}/{vol}", "--target", member)


def delete_unused_physical_networks(ctx: ssl.SSLContext, remote: str, base_url: str) -> None:
    """Delete auto-created unused managed physical networks so heterogeneous nodes can join."""
    networks = incus_api(ctx, base_url, "/1.0/networks?recursion=1").get("metadata") or []
    for net in networks:
        if not isinstance(net, dict):
            continue
        if (
            net.get("managed") is True
            and net.get("type") == "physical"
            and (net.get("used_by") or []) == []
            and (net.get("config") or {}).get("volatile.last_state.created") == "false"
        ):
            run_incus("network", "delete", f"{remote}:{net['name']}")


def cmd_init(args: argparse.Namespace) -> int:
    """Initialize Incus clustering on the bootstrap IncusOS host idempotently."""
    name = args.name or args.remote
    existing_url = remote_url(args.remote)
    addr = normalize_address(args.address or existing_url or seed_management_address(name))
    base_url = f"https://{addr}"

    if existing_url is None:
        run_incus("remote", "add", args.remote, base_url, "--accept-certificate")

    ctx = build_mtls_context()
    cluster_meta = incus_api(ctx, base_url, "/1.0/cluster").get("metadata") or {}
    if cluster_meta.get("enabled") is True:
        print(f"Cluster is already enabled on {args.remote} (server_name={cluster_meta.get('server_name')}).")
        run_incus("cluster", "list", f"{args.remote}:")
        return 0

    delete_unused_physical_networks(ctx, args.remote, base_url)
    run_incus("config", "set", f"{args.remote}:", f"cluster.https_address={addr}")
    run_incus("cluster", "enable", f"{args.remote}:", name)

    # Enabling clustering replaces the standalone server TLS cert with the cluster CA cert.
    run_incus("remote", "remove", args.remote)
    run_incus("remote", "add", args.remote, base_url, "--accept-certificate")
    run_incus("cluster", "list", f"{args.remote}:")
    return 0


def cmd_join(args: argparse.Namespace) -> int:
    """Join a standalone IncusOS node to the cluster and configure local system volumes."""
    cluster_url = remote_url(args.cluster_remote)
    if cluster_url is None:
        raise RuntimeError(f"Cluster remote '{args.cluster_remote}' is not configured.")
    cluster_url = cluster_url.rstrip("/")

    ctx = build_mtls_context()
    cluster_meta = incus_api(ctx, cluster_url, "/1.0/cluster").get("metadata") or {}
    if cluster_meta.get("enabled") is not True:
        raise RuntimeError(
            f"Clustering is not enabled on '{args.cluster_remote}'. Run 'task cluster:init' first."
        )

    members = incus_api(ctx, cluster_url, "/1.0/cluster/members").get("metadata") or []
    already_member = any(
        (isinstance(m, str) and m.rstrip("/").endswith(f"/{args.name}"))
        or (isinstance(m, dict) and m.get("server_name") == args.name)
        for m in members
    )

    if already_member:
        print(f"Member {args.name} is already part of cluster {args.cluster_remote}.")
    else:
        member_addr = normalize_address(args.address or seed_management_address(args.name))
        member_base = f"https://{member_addr}"

        member_info = incus_api(ctx, member_base, "/1.0").get("metadata") or {}
        if member_info.get("auth") != "trusted":
            raise RuntimeError(
                f"Local client certificate is not trusted on {member_base} (auth={member_info.get('auth')!r})."
            )

        cluster_info = incus_api(ctx, cluster_url, "/1.0").get("metadata") or {}
        cluster_cert = (cluster_info.get("environment") or {})["certificate"]
        cluster_addr = normalize_address((cluster_info.get("config") or {}).get("cluster.https_address") or cluster_url)

        incus_api(ctx, member_base, "/1.0", method="PATCH", payload={"config": {"cluster.https_address": member_addr}})

        # Keep the one-time join token in memory; never print it to stdout or logs.
        token = run_incus("cluster", "add", f"{args.cluster_remote}:{args.name}", "--quiet", capture=True).stdout.strip()
        if not token:
            raise RuntimeError(f"Empty join token returned for {args.name}.")

        join_res = incus_api(
            ctx,
            member_base,
            "/1.0/cluster",
            method="PUT",
            payload={
                "enabled": True,
                "server_name": args.name,
                "server_address": member_addr,
                "cluster_address": cluster_addr,
                "cluster_certificate": cluster_cert,
                "cluster_token": token,
                "member_config": [
                    {"entity": "storage-pool", "name": args.pool, "key": "source", "value": args.zfs_source},
                    {"entity": "storage-pool", "name": args.pool, "key": "zfs.pool_name", "value": args.zfs_source},
                ],
            },
            timeout=30,
        )
        if op_url := join_res.get("operation"):
            wait_meta = incus_api(ctx, member_base, f"{op_url}/wait?timeout=120", timeout=130).get("metadata") or {}
            if wait_meta.get("status") != "Success":
                raise RuntimeError(f"Cluster join operation failed for {args.name}: {wait_meta}")

    ensure_system_volumes(args.cluster_remote, args.name, args.pool)

    # Joined nodes switch to the cluster server cert, so drop any stale standalone remote.
    if args.name != args.cluster_remote and remote_url(args.name) is not None:
        run_incus("remote", "remove", args.name)

    run_incus("cluster", "list", f"{args.cluster_remote}:")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for cluster initialization and member joining."""
    parser = argparse.ArgumentParser(description="Initialize and join IncusOS cluster members.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Enable clustering on the bootstrap IncusOS node.")
    init_parser.add_argument("--remote", default="beelink-eq14-01", help="Incus remote name for the bootstrap node.")
    init_parser.add_argument("--name", default=None, help="Cluster member name (defaults to --remote).")
    init_parser.add_argument("--address", default=None, help="Explicit IP[:port] (defaults to remote URL or seed).")

    join_parser = subparsers.add_parser("join", help="Join an IncusOS node to the cluster.")
    join_parser.add_argument("--cluster-remote", default="beelink-eq14-01", help="Existing Incus cluster remote.")
    join_parser.add_argument("--name", required=True, help="Joining member name and seed directory name.")
    join_parser.add_argument("--address", default=None, help="Explicit joining IP[:port] (defaults to seed).")
    join_parser.add_argument("--pool", default="local", help="Cluster storage pool name (default: local).")
    join_parser.add_argument("--zfs-source", default="local/incus", help="ZFS dataset source (default: local/incus).")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Dispatch CLI subcommands."""
    args = parse_args(argv)
    try:
        if args.command == "init":
            return cmd_init(args)
        if args.command == "join":
            return cmd_join(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
