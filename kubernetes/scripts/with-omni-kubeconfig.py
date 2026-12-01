#!/usr/bin/env python3
"""Run a command with a short-lived ephemeral Omni service-account kubeconfig."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

DEFAULT_CLUSTER = "kube-internal"
DEFAULT_TTL = "2m"
DEFAULT_USER = "bootstrap"
OMNICTL_WRAPPER = Path(__file__).resolve().parents[2] / "omni" / "scripts" / "omnictl-openbao.py"


@dataclass(frozen=True)
class KubeconfigSpec:
    """Ephemeral Omni service-account kubeconfig request parameters."""

    cluster: str
    ttl: str
    user: str


def preferred_temp_parent() -> str | None:
    """Use RAM-backed /dev/shm when writable (Linux), falling back to OS temp dir."""
    shm = Path("/dev/shm")
    if shm.is_dir() and os.access(shm, os.W_OK):
        return str(shm)
    return None


def mint_kubeconfig(dest: Path, spec: KubeconfigSpec) -> None:
    """Fetch a short-lived Omni service-account kubeconfig without printing secrets."""
    subprocess.run(
        [
            str(OMNICTL_WRAPPER),
            "kubeconfig",
            str(dest),
            "-c",
            spec.cluster,
            "--service-account",
            "--user",
            spec.user,
            "--ttl",
            spec.ttl,
            "--merge=false",
            "-f",
        ],
        stdout=subprocess.DEVNULL,
        check=True,
    )
    os.chmod(dest, 0o600)


def run_with_ephemeral_kubeconfig(spec: KubeconfigSpec, cmd: list[str]) -> int:
    """Mint a temporary kubeconfig, run cmd with KUBECONFIG set, and always delete on exit."""
    proc: subprocess.Popen[bytes] | None = None

    def handle_signal(signum: int, _frame: object) -> None:
        if proc is not None and proc.poll() is None:
            proc.terminate()
        raise SystemExit(128 + signum)

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, handle_signal)

    with tempfile.TemporaryDirectory(prefix="omni-kubeconfig-", dir=preferred_temp_parent()) as tmpdir:
        os.chmod(tmpdir, 0o700)
        kc_path = Path(tmpdir) / "kubeconfig"
        mint_kubeconfig(kc_path, spec)

        env = os.environ.copy()
        env["KUBECONFIG"] = str(kc_path)
        proc = subprocess.Popen(cmd, env=env)
        try:
            return proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def parse_args() -> tuple[KubeconfigSpec, list[str]]:
    """Parse wrapper options and wrapped command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cluster", default=DEFAULT_CLUSTER, help="Omni cluster name")
    parser.add_argument("--ttl", default=DEFAULT_TTL, help="Service account kubeconfig TTL")
    parser.add_argument("--user", default=DEFAULT_USER, help="Service account subject name")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command to execute")
    ns = parser.parse_args()

    cmd = list(ns.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.error("a command after '--' is required")

    return KubeconfigSpec(cluster=ns.cluster, ttl=ns.ttl, user=ns.user), cmd


def main() -> int:
    """Execute command using caller KUBECONFIG if set, otherwise mint a short-lived one."""
    spec, cmd = parse_args()
    if os.environ.get("KUBECONFIG"):
        os.execvp(cmd[0], cmd)
        return 0
    return run_with_ephemeral_kubeconfig(spec, cmd)


if __name__ == "__main__":
    raise SystemExit(main())
