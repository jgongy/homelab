#!/usr/bin/env python3
"""Read-only audit of orphaned Proxmox ZFS VM/CT zvols across cluster nodes."""

from __future__ import annotations

import concurrent.futures
import pathlib
import re
import subprocess
import sys
from typing import NamedTuple


class HostEntry(NamedTuple):
    name: str
    address: str


class Finding(NamedTuple):
    host: str
    zvol: str
    used_bytes: int
    volsize_bytes: int
    reason: str


SCRIPT = r"""
sudo bash -c '
echo "=== ZVOLS ==="
zfs list -H -p -t volume -o name,used,volsize 2>/dev/null || true
echo "=== QM ==="
qm list 2>/dev/null || true
echo "=== PCT ==="
pct list 2>/dev/null || true
echo "=== PVESR ==="
pvesr list 2>/dev/null || true
'
"""


def parse_hosts_yaml(hosts_path: pathlib.Path) -> list[HostEntry]:
    """Extract Proxmox node names and ansible_host addresses without external deps."""
    hosts: list[HostEntry] = []
    in_desktops_or_laptops = False
    in_hosts_block = False
    current_host: str | None = None

    for raw_line in hosts_path.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()

        if indent == 0:
            in_desktops_or_laptops = stripped in ("desktops:", "laptops:")
            in_hosts_block = False
            current_host = None
            continue

        if not in_desktops_or_laptops:
            continue

        if indent == 2 and stripped == "hosts:":
            in_hosts_block = True
            current_host = None
            continue
        if indent == 2:
            in_hosts_block = False
            current_host = None
            continue

        if not in_hosts_block:
            continue

        if indent == 4 and stripped.endswith(":"):
            current_host = stripped[:-1]
        elif indent == 6 and current_host and stripped.startswith("ansible_host:"):
            val = stripped.split(":", 1)[1].strip().strip('"').strip("'")
            hosts.append(HostEntry(name=current_host, address=val))
            current_host = None

    return hosts


def human_bytes(num_bytes: int) -> str:
    """Format byte counts concisely for terminal output."""
    val = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.2f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


def query_host(entry: HostEntry, ssh_key: pathlib.Path) -> tuple[str, str]:
    """Run read-only ZFS/qm/pct/pvesr inspection on one Proxmox host."""
    res = subprocess.run(
        [
            "ssh",
            "-i",
            str(ssh_key),
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "ConnectTimeout=10",
            f"admin@{entry.address}",
            SCRIPT,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise RuntimeError(f"SSH to {entry.name} ({entry.address}) failed: {res.stderr.strip()}")
    return entry.name, res.stdout


def parse_sections(output: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in output.splitlines():
        m = re.match(r"^=== (\w+) ===$", line)
        if m:
            current = m.group(1)
            sections[current] = []
        elif current is not None and line.strip():
            sections[current].append(line)
    return sections


def main() -> int:
    repo_proxmox_dir = pathlib.Path(__file__).resolve().parent.parent
    hosts_path = repo_proxmox_dir / "ansible" / "hosts.yaml"
    ssh_key = pathlib.Path.home() / ".ssh" / "id_rsa"

    hosts = parse_hosts_yaml(hosts_path)
    if not hosts:
        print(f"ERROR: No hosts parsed from {hosts_path}", file=sys.stderr)
        return 2

    raw_by_host: dict[str, dict[str, list[str]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(hosts)) as ex:
        futs = {ex.submit(query_host, h, ssh_key): h for h in hosts}
        for fut in concurrent.futures.as_completed(futs):
            name, out = fut.result()
            raw_by_host[name] = parse_sections(out)

    # Replication jobs are cluster-wide in /etc/pve/replication.cfg.
    replicas_by_node: dict[str, set[str]] = {h.name: set() for h in hosts}
    for sections in raw_by_host.values():
        pvesr_lines = sections.get("PVESR", [])
        for line in pvesr_lines[1:]:
            cols = line.split()
            if len(cols) < 5:
                continue
            job_id, target, enabled = cols[0], cols[1], cols[-1]
            if enabled.lower() != "yes":
                continue
            vmid = job_id.split("-", 1)[0]
            target_node = target.split("/", 1)[-1]
            if vmid.isdigit() and target_node in replicas_by_node:
                replicas_by_node[target_node].add(vmid)

    findings: list[Finding] = []
    for host_name in sorted(raw_by_host):
        sections = raw_by_host[host_name]
        local_vmids: set[str] = set()
        for line in sections.get("QM", [])[1:] + sections.get("PCT", [])[1:]:
            cols = line.split()
            if cols and cols[0].isdigit():
                local_vmids.add(cols[0])

        allowed_vmids = local_vmids | replicas_by_node.get(host_name, set())

        for line in sections.get("ZVOLS", []):
            cols = line.split("\t")
            if len(cols) != 3:
                continue
            zvol, used_s, volsize_s = cols
            if "/templates/" in zvol:
                continue
            basename = zvol.rsplit("/", 1)[-1]
            if basename.startswith("vm-9999-pvc-"):
                continue
            m = re.match(r"^(?:vm|subvol)-(\d+)-", basename)
            if not m:
                continue
            vmid = m.group(1)
            if vmid not in allowed_vmids:
                used_b = int(used_s) if used_s.isdigit() else 0
                vol_b = int(volsize_s) if volsize_s.isdigit() else 0
                findings.append(
                    Finding(
                        host=host_name,
                        zvol=zvol,
                        used_bytes=used_b,
                        volsize_bytes=vol_b,
                        reason=f"VM/CT {vmid} not present in qm/pct list or active pvesr replicas on {host_name}",
                    )
                )

    if not findings:
        print(f"OK: Audited {len(raw_by_host)} Proxmox hosts; 0 orphaned VM/CT ZFS zvols found.")
        return 0

    total_used = sum(f.used_bytes for f in findings)
    print(f"FOUND {len(findings)} orphaned ZFS zvol(s) (~{human_bytes(total_used)} referenced):\n")
    print(f"{'HOST':<18} {'ZVOL':<32} {'USED':>10} {'VOLSIZE':>10}  REASON")
    print("-" * 100)
    for f in findings:
        print(
            f"{f.host:<18} {f.zvol:<32} {human_bytes(f.used_bytes):>10} "
            f"{human_bytes(f.volsize_bytes):>10}  {f.reason}"
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
