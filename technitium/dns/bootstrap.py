#!/usr/bin/env python3
"""Bootstrap octoDNS zones on a single Technitium node over an SSH HTTP tunnel."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

DEFAULT_HOST_BY_TARGET = {
    "technitium-00": "10.0.53.5",
    "technitium-01": "10.0.53.6",
}


def pick_local_port() -> int:
    """Return an ephemeral localhost TCP port for the SSH tunnel."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_tunnel(local_port: int, ssh_proc: subprocess.Popen[bytes], timeout_s: float = 15.0) -> None:
    """Wait until the forwarded localhost port accepts TCP connections or SSH exits."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if ssh_proc.poll() is not None:
            raise RuntimeError(f"ssh tunnel exited unexpectedly with code {ssh_proc.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", local_port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise TimeoutError(f"timed out waiting for SSH tunnel on 127.0.0.1:{local_port}")


def build_bootstrap_config(config_path: Path, target: str, local_port: int) -> dict:
    """Build an octoDNS config targeting one node via http://127.0.0.1:<local_port>."""
    with config_path.open("r", encoding="utf-8") as fh:
        raw_cfg = yaml.safe_load(fh)

    providers = raw_cfg.get("providers") or {}
    if target not in providers:
        raise KeyError(f"provider {target!r} not found in {config_path}")
    if "config" not in providers:
        raise KeyError(f"source provider 'config' not found in {config_path}")

    source_cfg = dict(providers["config"])
    zone_dir = Path(source_cfg["directory"])
    if not zone_dir.is_absolute():
        zone_dir = (config_path.parent / zone_dir).resolve()
    source_cfg["directory"] = str(zone_dir)

    target_cfg = dict(providers[target])
    target_cfg["host"] = "127.0.0.1"
    target_cfg["port"] = local_port
    target_cfg["scheme"] = "http"

    bootstrap_zones = {}
    for zone_name, zone_cfg in (raw_cfg.get("zones") or {}).items():
        if target in (zone_cfg.get("targets") or []):
            bootstrap_zones[zone_name] = {
                "sources": list(zone_cfg.get("sources") or ["config"]),
                "targets": [target],
            }

    return {
        "manager": raw_cfg.get("manager", {}),
        "processors": raw_cfg.get("processors", {}),
        "providers": {
            "config": source_cfg,
            target: target_cfg,
        },
        "zones": bootstrap_zones,
    }


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Parse bootstrap options and forward remaining flags to octoDNS."""
    parser = argparse.ArgumentParser(
        description="Run octoDNS sync against one Technitium node over an SSH HTTP tunnel."
    )
    parser.add_argument("--config-file", default="config.yaml", help="Path to octoDNS config.yaml.")
    parser.add_argument(
        "--target",
        choices=sorted(DEFAULT_HOST_BY_TARGET),
        default="technitium-00",
        help="Target Technitium provider to bootstrap.",
    )
    parser.add_argument("--host", default="", help="SSH host/IP override for the target node.")
    parser.add_argument("--ssh-user", default="admin", help="SSH username for the target node.")
    parser.add_argument("--ssh-key", default="~/.ssh/id_rsa", help="SSH private key path.")
    parser.add_argument("--remote-port", type=int, default=5380, help="Remote Technitium HTTP port.")
    return parser.parse_known_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Open an SSH tunnel to localhost HTTP on one Technitium node and run octoDNS sync."""
    args, extra_args = parse_args(sys.argv[1:] if argv is None else argv)
    config_path = Path(args.config_file).resolve()
    host = args.host or DEFAULT_HOST_BY_TARGET[args.target]
    local_port = pick_local_port()
    bootstrap_cfg = build_bootstrap_config(config_path, args.target, local_port)

    ssh_cmd = [
        "ssh",
        "-N",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=3",
        "-L",
        f"127.0.0.1:{local_port}:127.0.0.1:{args.remote_port}",
    ]
    if args.ssh_key:
        ssh_cmd.extend(["-i", os.path.expanduser(args.ssh_key)])
    ssh_cmd.append(f"{args.ssh_user}@{host}")

    octodns_sync = Path(sys.executable).parent / "octodns-sync"
    if not octodns_sync.exists():
        raise FileNotFoundError(f"octodns-sync not found next to {sys.executable}")

    with tempfile.TemporaryDirectory(prefix="octodns-bootstrap-") as tmpdir:
        os.chmod(tmpdir, 0o700)
        tmp_cfg = Path(tmpdir) / "config.yaml"
        with tmp_cfg.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(bootstrap_cfg, fh, sort_keys=False)
        os.chmod(tmp_cfg, 0o600)

        ssh_proc = subprocess.Popen(ssh_cmd)
        try:
            wait_for_tunnel(local_port, ssh_proc)
            result = subprocess.run([str(octodns_sync), f"--config-file={tmp_cfg}", *extra_args], check=False)
            return result.returncode
        finally:
            if ssh_proc.poll() is None:
                ssh_proc.terminate()
                try:
                    ssh_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    ssh_proc.kill()
                    ssh_proc.wait()


if __name__ == "__main__":
    raise SystemExit(main())
