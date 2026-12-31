#!/usr/bin/env python3
"""Install Operations Center CLI, deploy the IncusOS VM, and save recovery keys."""

from __future__ import annotations

import argparse
import datetime
import gzip
import hashlib
import ipaddress
import json
import os
import pathlib
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any, Callable, TypeVar

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))

from cluster import (  # noqa: E402
    INCUS_ROOT,
    build_mtls_context,
    find_incus_client_certs,
    incus_api,
    normalize_address,
    remote_url,
    run_incus,
)

DEFAULT_OC_VERSION = "v0.12.0"
OC_MACOS_ASSET = "operations-center.macos.aarch64"
CUSTOMIZER_BASE_URL = "https://incusos-customizer.linuxcontainers.org"
DEFAULT_INSTALL_PATH = "~/.local/bin/operations-center"
DEFAULT_OC_CONFIG_DIR = "~/Library/Application Support/operations-center"
DEFAULT_RECOVERY_PATH = str(INCUS_ROOT / "recovery" / "operations-center.sops.yaml")
GZIP_MAGIC_BYTES = b"\x1f\x8b"
ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
T = TypeVar("T")


def sha256_file(path: pathlib.Path) -> str:
    """Compute lowercase hex SHA-256 digest of path."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def write_atomic(dest: pathlib.Path, data: bytes, mode: int) -> None:
    """Atomically write bytes to dest with exact file permissions."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
    tmp_path = pathlib.Path(tmp_name)
    try:
        os.chmod(tmp_path, mode)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def download_file(url: str, dest: pathlib.Path, *, timeout: int = 180) -> None:
    """Download an HTTP/HTTPS resource to dest."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out, length=1024 * 1024)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace").strip()
        raise RuntimeError(f"GET {url} failed ({exc.code}): {body or exc.reason}") from exc


def poll_until(timeout_s: int, label: str, check_fn: Callable[[], T | None], *, interval_s: int = 5) -> T:
    """Poll check_fn every interval_s until it returns a truthy value or times out."""
    deadline = time.monotonic() + timeout_s
    last_log = 0.0
    last_err = ""
    while time.monotonic() < deadline:
        try:
            if result := check_fn():
                return result
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        now = time.monotonic()
        if now - last_log >= 30.0:
            suffix = f"; last={last_err}" if last_err else ""
            print(f"Waiting for {label} ({max(0, int(deadline - now))}s remaining{suffix})...")
            last_log = now
        time.sleep(interval_s)
    suffix = f" (last={last_err})" if last_err else ""
    raise RuntimeError(f"Timed out waiting for {label} after {timeout_s}s{suffix}.")


def cmd_cli(args: argparse.Namespace) -> int:
    """Download SHA-256 verified macOS ARM64 operations-center CLI and sync mTLS certs."""
    version = args.version if args.version.startswith("v") else f"v{args.version}"
    ver_no_v = version.removeprefix("v")
    release_base = f"https://github.com/FuturFusion/operations-center/releases/download/{version}"
    install_path = pathlib.Path(args.install_path).expanduser()
    config_dir = pathlib.Path(args.config_dir).expanduser()

    with urllib.request.urlopen(f"{release_base}/operations-center_{ver_no_v}_checksums.txt", timeout=60) as resp:
        checksums_lines = resp.read().decode().splitlines()
    expected_sha = next(
        (
            parts[0].lower()
            for line in checksums_lines
            if len(parts := line.strip().split()) >= 2 and parts[1].lstrip("*") == OC_MACOS_ASSET
        ),
        None,
    )
    if not expected_sha:
        raise RuntimeError(f"Checksum entry for '{OC_MACOS_ASSET}' not found in {version} release.")

    if install_path.is_file() and sha256_file(install_path) == expected_sha:
        os.chmod(install_path, 0o755)
        print(f"operations-center {version} already installed and verified at {install_path}.")
    else:
        with tempfile.TemporaryDirectory(prefix="oc-cli-") as tmp_dir_str:
            os.chmod(tmp_dir_str, 0o700)
            tmp_bin = pathlib.Path(tmp_dir_str) / OC_MACOS_ASSET
            print(f"Downloading {OC_MACOS_ASSET} ({version})...")
            download_file(f"{release_base}/{OC_MACOS_ASSET}", tmp_bin)
            if (actual_sha := sha256_file(tmp_bin)) != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch for {OC_MACOS_ASSET}: expected {expected_sha}, got {actual_sha}.")
            write_atomic(install_path, tmp_bin.read_bytes(), 0o755)
            print(f"Installed operations-center {version} (sha256 {actual_sha}) to {install_path}.")

    src_cert, src_key = find_incus_client_certs()
    config_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(config_dir, 0o700)
    for src, name, mode in ((src_cert, "client.crt", 0o644), (src_key, "client.key", 0o600)):
        write_atomic(config_dir / name, src.read_bytes(), mode)
    print(f"Synced Incus mTLS client credentials to {config_dir}.")
    return 0


def download_custom_iso(args: argparse.Namespace, client_cert_pem: str, dest: pathlib.Path) -> None:
    """Request and prepare an IncusOS Operations Center ISO from the customizer API."""
    payload = {
        "type": "iso",
        "architecture": "x86_64",
        "seeds": {
            "install": {"version": "1", "force_install": True, "force_reboot": False},
            "applications": {"version": "1", "applications": [{"name": "operations-center"}]},
            "operations-center": {"version": "1", "trusted_client_certificates": [client_cert_pem], "apply_defaults": True},
            "network": {
                "version": "1",
                "dns": {
                    "hostname": args.name,
                    "domain": "incus.internal.jackie.gg",
                    "search_domains": ["incus.internal.jackie.gg", "internal.jackie.gg"],
                    "nameservers": ["10.16.0.53", "fd0d:5283:9200:53::53"],
                },
                "time": {"ntp_servers": ["0.pool.ntp.org", "1.pool.ntp.org", "2.pool.ntp.org"], "timezone": "UTC"},
                "interfaces": [
                    {
                        "name": "enp5s0",
                        "hwaddr": args.mac,
                        "required_for_online": "both",
                        "roles": ["management"],
                        "addresses": [args.ipv4, args.ipv6],
                        "routes": [
                            {"to": "0.0.0.0/0", "via": args.gateway_v4},
                            {"to": "::/0", "via": args.gateway_v6},
                        ],
                    }
                ],
            },
        },
    }
    req = urllib.request.Request(
        f"{CUSTOMIZER_BASE_URL}/1.0/images",
        method="POST",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace").strip()
        raise RuntimeError(f"Customizer POST /1.0/images failed ({exc.code}): {body or exc.reason}") from exc

    image_rel = (result.get("metadata") or {}).get("image")
    if result.get("status_code") != 200 or not image_rel:
        raise RuntimeError(f"Unexpected customizer response: {result}")

    image_url = image_rel if str(image_rel).startswith("http") else f"{CUSTOMIZER_BASE_URL}{image_rel}"
    print(f"Downloading custom Operations Center ISO from {CUSTOMIZER_BASE_URL}...")
    download_path = dest.parent / f"{dest.name}.download"
    try:
        download_file(image_url, download_path, timeout=300)
        with download_path.open("rb") as handle:
            is_gzip = handle.read(len(GZIP_MAGIC_BYTES)) == GZIP_MAGIC_BYTES
        if is_gzip:
            print("Decompressing gzip-compressed Operations Center ISO...")
            with gzip.open(download_path, "rb") as src, dest.open("wb") as out:
                shutil.copyfileobj(src, out, length=1024 * 1024)
        else:
            os.replace(download_path, dest)
    finally:
        download_path.unlink(missing_ok=True)

    if dest.stat().st_size <= 0:
        raise RuntimeError(f"Downloaded Operations Center ISO is empty: {dest}")
    print(f"Prepared Operations Center ISO ({dest.stat().st_size / (1024 * 1024):.1f} MiB).")


def delete_iso_volume_if_exists(remote: str, pool: str, vol_name: str, target: str | None) -> None:
    """Delete an ISO custom storage volume if present."""
    target_args = ["--target", target] if target else []
    probe = subprocess.run(
        ["incus", "storage", "volume", "show", f"{remote}:{pool}", vol_name, *target_args],
        capture_output=True,
        check=False,
    )
    if probe.returncode == 0:
        run_incus("storage", "volume", "delete", f"{remote}:{pool}", vol_name, *target_args)


def get_instance_record(remote: str, name: str) -> dict[str, Any] | None:
    """Return the exact Incus instance JSON dict if present, else None."""
    proc = run_incus("list", f"{remote}:", f"^{name}$", "--format", "json", capture=True)
    return next((item for item in json.loads(proc.stdout) if isinstance(item, dict) and item.get("name") == name), None)


def resolve_target_and_bridge(
    ctx: ssl.SSLContext, args: argparse.Namespace, instance: dict[str, Any] | None
) -> tuple[str | None, str | None]:
    """Resolve target cluster member (if clustered) and host bridge parent for the VM."""
    raw_url = remote_url(args.remote)
    if raw_url is None:
        raise RuntimeError(f"Incus remote '{args.remote}' is not configured.")
    base_url = f"https://{normalize_address(raw_url)}"

    target: str | None = None
    if (incus_api(ctx, base_url, "/1.0/cluster").get("metadata") or {}).get("enabled") is True:
        loc = str((instance or {}).get("location") or "").strip()
        target = args.target or (loc if loc and loc != "none" else None)
        if not target:
            members = incus_api(ctx, base_url, "/1.0/cluster/members?recursion=1").get("metadata") or []
            names = sorted(str(m["server_name"]) for m in members if isinstance(m, dict) and m.get("server_name"))
            raise RuntimeError(
                f"Clustered remote '{args.remote}' requires --target / HOST=<member>. "
                f"Available members: {', '.join(names) or '(none)'}."
            )

    bridge = args.bridge
    if instance is None and not bridge:
        query = f"?target={target}" if target else ""
        net_cfg = (incus_api(ctx, base_url, f"/os/1.0/system/network{query}").get("metadata") or {}).get("config") or {}
        vlans = [v for v in (net_cfg.get("vlans") or []) if isinstance(v, dict)]
        vlan_id = int(args.vlan)
        bridge = (
            next((str(v.get("parent") or "").strip() for v in vlans if v.get("id") == vlan_id and v.get("parent")), "")
            or next(
                (str(v.get("parent") or "").strip() for v in vlans if "management" in (v.get("roles") or []) and v.get("parent")),
                "",
            )
            or next(
                (
                    str(i.get("name") or "").strip()
                    for i in (net_cfg.get("interfaces") or [])
                    if isinstance(i, dict) and "management" in (i.get("roles") or []) and i.get("name")
                ),
                "",
            )
        ) or None
        if not bridge:
            raise RuntimeError(
                f"Could not auto-detect management bridge parent for VLAN {vlan_id} on "
                f"target '{target or args.remote}'; pass --bridge <iface>."
            )
    return target, bridge


def cmd_vm(args: argparse.Namespace) -> int:
    """Create, boot, detach install media from, and register the Operations Center VM."""
    ipv4_ip = str(ipaddress.ip_interface(args.ipv4).ip)
    base_url = f"https://{normalize_address(ipv4_ip)}"
    cli = str(pathlib.Path(args.cli_path).expanduser())
    if not pathlib.Path(cli).is_file():
        raise RuntimeError(f"Operations Center CLI not found at {cli}. Run 'task incus:oc:install-arm64-cli' first.")

    cert_path, _ = find_incus_client_certs()
    ctx = build_mtls_context()
    iso_vol = f"{args.name}-install.iso"
    instance = get_instance_record(args.remote, args.name)
    target, bridge = resolve_target_and_bridge(ctx, args, instance)
    target_args = ["--target", target] if target else []

    if instance is None:
        assert bridge is not None
        with tempfile.TemporaryDirectory(prefix="oc-iso-") as tmp_dir_str:
            os.chmod(tmp_dir_str, 0o700)
            iso_path = pathlib.Path(tmp_dir_str) / iso_vol
            download_custom_iso(args, cert_path.read_text(), iso_path)
            delete_iso_volume_if_exists(args.remote, args.pool, iso_vol, target)
            print(f"Importing '{iso_vol}' into {args.remote}:{args.pool} (target={target or args.remote})...")
            run_incus("storage", "volume", "import", f"{args.remote}:{args.pool}", str(iso_path), iso_vol, "--type=iso", *target_args)

        print(f"Creating VM {args.remote}:{args.name} on {target or args.remote} (bridge={bridge})...")
        run_incus(
            "init", "--empty", "--vm", f"{args.remote}:{args.name}", *target_args,
            "-c", "security.secureboot=false",
            "-c", "boot.autostart=true",
            "-c", "boot.autostart.priority=80",
            "-c", f"limits.cpu={args.cpu}",
            "-c", f"limits.memory={args.memory}",
            "-d", f"root,size={args.disk}",
            "-d", "root,boot.priority=10",
        )
        run_incus("config", "device", "add", f"{args.remote}:{args.name}", "eth0", "nic", "nictype=bridged", f"parent={bridge}", f"vlan={args.vlan}", f"hwaddr={args.mac}")
        run_incus("config", "device", "add", f"{args.remote}:{args.name}", "vtpm", "tpm")
        run_incus("config", "device", "add", f"{args.remote}:{args.name}", "boot-media", "disk", f"pool={args.pool}", f"source={iso_vol}", "boot.priority=5")
        run_incus("start", f"{args.remote}:{args.name}")
    elif str(instance.get("status") or "").lower() != "running":
        run_incus("start", f"{args.remote}:{args.name}")

    instance = get_instance_record(args.remote, args.name) or {}
    if isinstance(boot_media := (instance.get("devices") or {}).get("boot-media"), dict):
        def _install_done() -> bool:
            proc = subprocess.run(["incus", "console", "--show-log", f"{args.remote}:{args.name}"], capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                return False
            collapsed = re.sub(r"\s+", "", ANSI_CSI_RE.sub("", proc.stdout.decode("utf-8", errors="ignore"))).lower()
            return "incusoswassuccessfullyinstalled" in collapsed or "pleaseremovetheinstallmedia" in collapsed

        poll_until(args.wait_timeout, f"IncusOS install on {args.remote}:{args.name}", _install_done)
        print("IncusOS installation complete; stopping VM and detaching boot-media...")
        if str(instance.get("status") or "").lower() != "stopped":
            run_incus("stop", "--force", f"{args.remote}:{args.name}")
        run_incus("config", "device", "remove", f"{args.remote}:{args.name}", "boot-media")
        delete_iso_volume_if_exists(args.remote, str(boot_media.get("pool") or args.pool), str(boot_media.get("source") or iso_vol), target)
        run_incus("start", f"{args.remote}:{args.name}")
    else:
        delete_iso_volume_if_exists(args.remote, args.pool, iso_vol, target)

    def _oc_api_ready() -> bool:
        root_meta = incus_api(ctx, base_url, "/1.0", timeout=5).get("metadata") or {}
        if root_meta.get("auth") not in ("trusted", "tls"):
            raise RuntimeError(f"untrusted auth={root_meta.get('auth')!r}")
        return incus_api(ctx, base_url, "/os/1.0/system/security", timeout=5).get("status_code") == 200

    poll_until(args.wait_timeout, base_url, _oc_api_ready)

    subprocess.run([cli, "--force-local", "remote", "remove", args.oc_remote], capture_output=True, check=False)
    subprocess.run([cli, "--force-local", "remote", "add", args.oc_remote, base_url, "--auth-type", "tls", "--accept-certificate"], check=True)
    subprocess.run([cli, "--force-local", "remote", "switch", args.oc_remote], check=True)

    def _self_registered() -> bool:
        proc = subprocess.run([cli, "provisioning", "server", "list", "--format", "json"], text=True, capture_output=True, check=False)
        return proc.returncode == 0 and bool(proc.stdout.strip()) and len(json.loads(proc.stdout)) >= 1

    poll_until(90, f"self-registration in '{args.oc_remote}'", _self_registered)
    subprocess.run([cli, "provisioning", "server", "list"], check=True)
    upd = subprocess.run([cli, "provisioning", "update", "list"], check=False)
    if upd.returncode != 0:
        print(f"Note: 'provisioning update list' exited {upd.returncode} (initial sync may still be running).")
    return 0


def encrypt_recovery_keys(sec_meta: dict[str, Any], hostname: str, output_path: pathlib.Path) -> None:
    """Encrypt IncusOS recovery keys with SOPS and verify round-trip decryption."""
    resolved_output = output_path.resolve()
    enc_keys = (sec_meta.get("config") or {}).get("encryption_recovery_keys") or []
    state = sec_meta.get("state") or {}
    pool_keys = state.get("pool_recovery_keys") or {}
    if not enc_keys:
        raise RuntimeError(f"No encryption_recovery_keys returned for {hostname}.")

    payload = {
        "hostname": hostname,
        "retrieved_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "encryption_recovery_keys": list(enc_keys),
        "pool_recovery_keys": dict(pool_keys),
        "drive_recovery_keys": state.get("drive_recovery_keys"),
    }
    enc_proc = subprocess.run(
        ["sops", "-e", "--input-type", "json", "--output-type", "yaml", "--filename-override", str(resolved_output), "/dev/stdin"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    write_atomic(resolved_output, enc_proc.stdout.encode("utf-8"), 0o644)

    decoded = json.loads(subprocess.run(["sops", "-d", "--output-type", "json", str(resolved_output)], text=True, capture_output=True, check=True).stdout)
    if (
        decoded.get("hostname") != hostname
        or len(decoded.get("encryption_recovery_keys") or []) != len(enc_keys)
        or len(decoded.get("pool_recovery_keys") or {}) != len(pool_keys)
    ):
        raise RuntimeError(f"SOPS round-trip verification failed for {resolved_output}.")

    print(f"Encrypted recovery keys to {resolved_output} ({len(enc_keys)} encryption key(s), {len(pool_keys)} pool key(s)).")


def cmd_save_recovery(args: argparse.Namespace) -> int:
    """Fetch IncusOS recovery keys, encrypt with SOPS, verify, and mark retrieved."""
    base_url = f"https://{normalize_address(args.address)}"
    output_path = pathlib.Path(args.output).resolve()

    ctx = build_mtls_context()
    sec_meta = incus_api(ctx, base_url, "/os/1.0/system/security").get("metadata") or {}
    encrypt_recovery_keys(sec_meta, args.hostname, output_path)
    incus_api(ctx, base_url, "/os/1.0/system/security/:retrieved", method="POST", payload={})
    post_state = (incus_api(ctx, base_url, "/os/1.0/system/security").get("metadata") or {}).get("state") or {}
    if post_state.get("encryption_recovery_keys_retrieved") is not True:
        raise RuntimeError(f"Host {base_url} did not report encryption_recovery_keys_retrieved=true after POST.")
    print(f"Marked recovery keys retrieved on {args.hostname} (secure_boot_enabled={post_state.get('secure_boot_enabled')}, tpm_status={post_state.get('tpm_status')}).")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description="Install Operations Center CLI and VM on IncusOS.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_cli = subparsers.add_parser("cli", help="Install macOS ARM64 operations-center CLI and sync certs.")
    p_cli.add_argument("--version", default=DEFAULT_OC_VERSION)
    p_cli.add_argument("--install-path", default=DEFAULT_INSTALL_PATH)
    p_cli.add_argument("--config-dir", default=DEFAULT_OC_CONFIG_DIR)

    p_vm = subparsers.add_parser("vm", help="Provision and verify Operations Center IncusOS VM.")
    p_vm.add_argument("--remote", default="beelink-eq14-01")
    p_vm.add_argument("--target", default=None)
    p_vm.add_argument("--name", default="operations-center")
    p_vm.add_argument("--pool", default="local")
    p_vm.add_argument("--bridge", default=None)
    p_vm.add_argument("--vlan", default="99")
    p_vm.add_argument("--mac", default="10:66:6a:00:02:10")
    p_vm.add_argument("--ipv4", default="10.0.1.254/23")
    p_vm.add_argument("--gateway-v4", default="10.0.0.1")
    p_vm.add_argument("--ipv6", default="fd0d:5283:9200:1000::254/64")
    p_vm.add_argument("--gateway-v6", default="fd0d:5283:9200:1000::1")
    p_vm.add_argument("--cpu", default="1")
    p_vm.add_argument("--memory", default="4GiB")
    p_vm.add_argument("--disk", default="50GiB")
    p_vm.add_argument("--oc-remote", default="homelab")
    p_vm.add_argument("--cli-path", default=DEFAULT_INSTALL_PATH)
    p_vm.add_argument("--wait-timeout", type=int, default=600)

    p_rec = subparsers.add_parser("save-recovery", help="Store IncusOS recovery keys in SOPS.")
    p_rec.add_argument("--address", default="10.0.1.254:8443")
    p_rec.add_argument("--hostname", default="operations-center")
    p_rec.add_argument("--output", default=DEFAULT_RECOVERY_PATH)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Dispatch CLI subcommands."""
    args = parse_args(argv)
    try:
        return {"cli": cmd_cli, "vm": cmd_vm, "save-recovery": cmd_save_recovery}[args.command](args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
