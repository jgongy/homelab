#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Manage Operations Center CLI, cold-start images, VM bootstrap, and IncusOS servers."""

from __future__ import annotations

import argparse, datetime, gzip, hashlib, ipaddress, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from typing import Any

import yaml

OC_ROOT = pathlib.Path(__file__).resolve().parent.parent
INCUS_ROOT = OC_ROOT.parent
CUSTOMIZER_URL = "https://incusos-customizer.linuxcontainers.org"
OC_URL = "https://[fd0d:5283:9200:1000::254]:8443"
OC_MACOS_ASSET = "operations-center.macos.aarch64"
ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def run(*cmd: str, stdin: str | None = None, capture: bool = False, check: bool = True, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, input=stdin, text=True, capture_output=capture, check=check, timeout=timeout)


def oc_cli(path: str | None = None) -> str:
    resolved = pathlib.Path(path or shutil.which("operations-center") or "~/.local/bin/operations-center").expanduser()
    if not resolved.is_file():
        raise RuntimeError(f"operations-center CLI not found at {resolved}.")
    return str(resolved)


def oc_json(cli: str, *args: str) -> Any:
    out = run(cli, *args, "--format", "json", capture=True).stdout.strip()
    return json.loads(out) if out else None


def find_client_certs() -> tuple[pathlib.Path, pathlib.Path]:
    dirs = [d for d in (os.environ.get("INCUS_CONF", "").strip(), "~/Library/Application Support/incus", "~/.config/incus") if d]
    for d in (pathlib.Path(p).expanduser() for p in dirs):
        if (d / "client.crt").is_file() and (d / "client.key").is_file():
            return d / "client.crt", d / "client.key"
    raise RuntimeError("Incus client.crt/client.key not found in $INCUS_CONF, ~/Library/Application Support/incus, or ~/.config/incus.")


def sha256_file(path: pathlib.Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def write_file(dest: pathlib.Path, data: bytes, mode: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(dest, mode)


def unpack_gz(src: pathlib.Path, dest: pathlib.Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as fh:
        is_gz = fh.read(2) == b"\x1f\x8b"
    if is_gz:
        with gzip.open(src, "rb") as gz, dest.open("wb") as out:
            shutil.copyfileobj(gz, out, 1024 * 1024)
        src.unlink(missing_ok=True)
    else:
        os.replace(src, dest)


def request_customizer_image(payload: dict[str, Any], dest: pathlib.Path, label: str) -> None:
    req = urllib.request.Request(f"{CUSTOMIZER_URL}/1.0/images", method="POST", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode())
    rel = (result.get("metadata") or {}).get("image")
    if result.get("status_code") != 200 or not rel:
        raise RuntimeError(f"Unexpected customizer response: {result}")
    url = rel if str(rel).startswith("http") else f"{CUSTOMIZER_URL}{rel}"
    print(f"Downloading {label} from {CUSTOMIZER_URL}...")
    dl = dest.parent / f".{dest.name}.download"
    try:
        with urllib.request.urlopen(url, timeout=300) as resp, dl.open("wb") as out:
            shutil.copyfileobj(resp, out, 1024 * 1024)
        unpack_gz(dl, dest)
    finally:
        dl.unlink(missing_ok=True)
    print(f"Prepared {label} at {dest} ({dest.stat().st_size / (1024 * 1024):.1f} MiB).")


def poll_until(timeout_s: int, label: str, fn: Any, interval_s: int = 5) -> Any:
    deadline, last_log, last_err = time.monotonic() + timeout_s, 0.0, ""
    while time.monotonic() < deadline:
        try:
            if res := fn():
                return res
        except Exception as exc:
            last_err = str(exc)
        if (now := time.monotonic()) - last_log >= 30.0:
            print(f"Waiting for {label} ({max(0, int(deadline - now))}s left" + (f"; {last_err}" if last_err else "") + ")...")
            last_log = now
        time.sleep(interval_s)
    raise RuntimeError(f"Timed out waiting for {label} after {timeout_s}s" + (f" ({last_err})." if last_err else "."))


def save_recovery_keys(cli: str, host: str, output_path: pathlib.Path, *, verify_trusted: bool = False) -> None:
    resolved = output_path.resolve()

    def read_security() -> dict[str, Any]:
        return yaml.safe_load(run(cli, "provisioning", "server", "os", "system", "security", "show", f"{host}:", capture=True).stdout) or {}

    sec = read_security()
    if not ((sec.get("state") or {}).get("encryption_recovery_keys_retrieved") is True and resolved.is_file()):
        enc_keys, state = (sec.get("config") or {}).get("encryption_recovery_keys") or [], sec.get("state") or {}
        pool_keys = state.get("pool_recovery_keys") or {}
        if not enc_keys:
            raise RuntimeError(f"No encryption_recovery_keys returned for {host}.")
        payload = {"hostname": host, "retrieved_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "encryption_recovery_keys": list(enc_keys), "pool_recovery_keys": dict(pool_keys), "drive_recovery_keys": state.get("drive_recovery_keys")}
        enc = run("sops", "-e", "--input-type", "json", "--output-type", "yaml", "--filename-override", str(resolved), "/dev/stdin", stdin=json.dumps(payload), capture=True).stdout
        write_file(resolved, enc.encode(), 0o644)
        dec = json.loads(run("sops", "-d", "--output-type", "json", str(resolved), capture=True).stdout)
        if dec.get("hostname") != host or len(dec.get("encryption_recovery_keys") or []) != len(enc_keys) or len(dec.get("pool_recovery_keys") or {}) != len(pool_keys):
            raise RuntimeError(f"SOPS round-trip verification failed for {resolved}.")
        print(f"Encrypted recovery keys to {resolved} ({len(enc_keys)} enc, {len(pool_keys)} pool).")
        run(cli, "provisioning", "server", "os", "system", "security", "retrieved", f"{host}:", capture=True)
    post = read_security().get("state") or {}
    if post.get("encryption_recovery_keys_retrieved") is not True or (verify_trusted and (post.get("secure_boot_enabled") is not True or post.get("tpm_status") != "ok" or post.get("system_state_is_trusted") is not True)):
        raise RuntimeError(f"Host {host} security state check failed: {post}")
    print(f"Verified {host} security state (retrieved=True, secure_boot={post.get('secure_boot_enabled')}, tpm={post.get('tpm_status')}).")


def cmd_cli(args: argparse.Namespace) -> int:
    ver = args.version if args.version.startswith("v") else f"v{args.version}"
    base = f"https://github.com/FuturFusion/operations-center/releases/download/{ver}"
    install_path, cfg_dir = pathlib.Path(args.install_path).expanduser(), pathlib.Path(args.config_dir).expanduser()
    with urllib.request.urlopen(f"{base}/operations-center_{ver.removeprefix('v')}_checksums.txt", timeout=60) as r:
        expected = next((p[0].lower() for line in r.read().decode().splitlines() if len(p := line.strip().split()) >= 2 and p[1].lstrip("*") == OC_MACOS_ASSET), None)
    if not expected:
        raise RuntimeError(f"Checksum for '{OC_MACOS_ASSET}' not found in {ver}.")
    if install_path.is_file() and sha256_file(install_path) == expected:
        os.chmod(install_path, 0o755)
        print(f"operations-center {ver} already verified at {install_path}.")
    else:
        with tempfile.TemporaryDirectory(prefix="oc-cli-") as tmp_dir:
            tmp_bin = pathlib.Path(tmp_dir) / OC_MACOS_ASSET
            with urllib.request.urlopen(f"{base}/{OC_MACOS_ASSET}", timeout=180) as r, tmp_bin.open("wb") as out:
                shutil.copyfileobj(r, out, 1024 * 1024)
            if (actual := sha256_file(tmp_bin)) != expected:
                raise RuntimeError(f"SHA-256 mismatch: expected {expected}, got {actual}.")
            write_file(install_path, tmp_bin.read_bytes(), 0o755)
            print(f"Installed operations-center {ver} to {install_path}.")
    src_cert, src_key = find_client_certs()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(cfg_dir, 0o700)
    for src, name, mode in ((src_cert, "client.crt", 0o644), (src_key, "client.key", 0o600)):
        write_file(cfg_dir / name, src.read_bytes(), mode)
    print(f"Synced Incus mTLS credentials to {cfg_dir}.")
    return 0


def cmd_vm(args: argparse.Namespace) -> int:
    cli, cert_path, name, pool, pargs = oc_cli(args.cli_path), find_client_certs()[0], "operations-center", "local", ["--project", args.project]

    def find_inst() -> dict[str, Any] | None:
        return next((i for i in json.loads(run("incus", "list", f"{args.remote}:", f"^{name}$", *pargs, "--format", "json", capture=True).stdout) if isinstance(i, dict) and i.get("name") == name), None)

    inst, target = find_inst(), args.target
    if (cl := run("incus", "cluster", "list", f"{args.remote}:", "--format", "json", capture=True, check=False)).returncode == 0 and (members := json.loads(cl.stdout or "[]")):
        loc = str((inst or {}).get("location") or "").strip()
        target = target or (loc if loc and loc != "none" else None)
        if not target:
            raise RuntimeError(f"Clustered remote '{args.remote}' requires --target / HOST=<member>. Available: {', '.join(sorted(str(m['server_name']) for m in members if isinstance(m, dict) and m.get('server_name')))}")
    targs, iso_vol = (["--target", target] if target else []), f"{name}-install.iso"

    def del_iso(p: str, v: str) -> None:
        if run("incus", "storage", "volume", "show", f"{args.remote}:{p}", v, *pargs, *targs, capture=True, check=False).returncode == 0:
            run("incus", "storage", "volume", "delete", f"{args.remote}:{p}", v, *pargs, *targs)

    if inst is None:
        payload = {"type": "iso", "architecture": "x86_64", "seeds": {"install": {"version": "1", "force_install": True, "force_reboot": False}, "applications": {"version": "1", "applications": [{"name": "operations-center"}]}, "operations-center": {"version": "1", "trusted_client_certificates": [cert_path.read_text()], "apply_defaults": True}, "network": {"version": "1", "dns": {"hostname": name, "domain": "incus.internal.jackie.gg", "search_domains": ["incus.internal.jackie.gg", "internal.jackie.gg"], "nameservers": ["10.16.0.53", "fd0d:5283:9200:53::53"]}, "time": {"ntp_servers": ["0.pool.ntp.org", "1.pool.ntp.org", "2.pool.ntp.org"], "timezone": "UTC"}, "interfaces": [{"name": "enp5s0", "hwaddr": "10:66:6a:00:02:10", "required_for_online": "both", "roles": ["management"], "addresses": ["10.0.1.254/23", "fd0d:5283:9200:1000::254/64"], "routes": [{"to": "0.0.0.0/0", "via": "10.0.0.1"}, {"to": "::/0", "via": "fd0d:5283:9200:1000::1"}]}]}}}
        with tempfile.TemporaryDirectory(prefix="oc-iso-") as tmp_dir:
            iso_path = pathlib.Path(tmp_dir) / iso_vol
            request_customizer_image(payload, iso_path, "Operations Center ISO")
            del_iso(pool, iso_vol)
            run("incus", "storage", "volume", "import", f"{args.remote}:{pool}", str(iso_path), iso_vol, "--type=iso", *pargs, *targs)
        run("incus", "init", "--empty", "--vm", f"{args.remote}:{name}", *pargs, *targs, "-c", "security.secureboot=false", "-c", "boot.autostart=true", "-c", "boot.autostart.priority=80", "-c", "limits.cpu=1", "-c", "limits.memory=2GiB", "-d", "root,size=50GiB", "-d", "root,boot.priority=10")
        for dev in (("eth0", "nic", "nictype=bridged", f"parent={args.bridge}", "vlan=99", "hwaddr=10:66:6a:00:02:10"), ("vtpm", "tpm"), ("boot-media", "disk", f"pool={pool}", f"source={iso_vol}", "boot.priority=5")):
            run("incus", "config", "device", "add", f"{args.remote}:{name}", *dev, *pargs)
        run("incus", "start", f"{args.remote}:{name}", *pargs)
    elif str(inst.get("status") or "").lower() != "running":
        run("incus", "start", f"{args.remote}:{name}", *pargs)
    inst = find_inst() or {}
    if isinstance(boot := (inst.get("devices") or {}).get("boot-media"), dict):
        poll_until(args.wait_timeout, f"IncusOS install on {args.remote}:{args.project}/{name}", lambda: (p := run("incus", "console", "--show-log", f"{args.remote}:{name}", *pargs, capture=True, check=False)).returncode == 0 and any(k in re.sub(r"\s+", "", ANSI_CSI_RE.sub("", p.stdout)).lower() for k in ("incusoswassuccessfullyinstalled", "pleaseremovetheinstallmedia")))
        if str(inst.get("status") or "").lower() != "stopped":
            run("incus", "stop", "--force", f"{args.remote}:{name}", *pargs)
        run("incus", "config", "device", "remove", f"{args.remote}:{name}", "boot-media", *pargs)
        del_iso(str(boot.get("pool") or pool), str(boot.get("source") or iso_vol))
        run("incus", "start", f"{args.remote}:{name}", *pargs)
    else:
        del_iso(pool, iso_vol)
    poll_until(args.wait_timeout, OC_URL, lambda: (run(cli, "--force-local", "remote", "remove", "homelab", capture=True, check=False), run(cli, "--force-local", "remote", "add", "homelab", OC_URL, "--auth-type", "tls", "--accept-certificate", capture=True, check=False).returncode == 0)[1])
    run(cli, "--force-local", "remote", "switch", "homelab")
    poll_until(90, "self-registration in 'homelab'", lambda: bool(oc_json(cli, "provisioning", "server", "list")))
    run(cli, "provisioning", "server", "list")
    run(cli, "provisioning", "update", "list", check=False)
    return 0


def cmd_save_recovery(args: argparse.Namespace) -> int:
    save_recovery_keys(oc_cli(args.cli_path), args.hostname, pathlib.Path(args.output))
    return 0


def _merge_named_list(defaults: list[dict[str, Any]], overrides: list[dict[str, Any]]) -> list[dict[str, Any]]:
    default_by_name = {item["name"]: item for item in defaults if isinstance(item, dict) and "name" in item}
    merged = []
    for item in overrides:
        base = default_by_name.get(item.get("name")) if isinstance(item, dict) else None
        if base is None:
            merged.append(dict(item))
            continue
        out: dict[str, Any] = {}
        for k, v in base.items():
            out[k] = item[k] if k in item else v
            if k == "name" and "hwaddr" in item and "hwaddr" not in base:
                out["hwaddr"] = item["hwaddr"]
            if k == "roles" and "addresses" in item and "addresses" not in base:
                out["addresses"] = item["addresses"]
        for k, v in item.items():
            out.setdefault(k, v)
        merged.append(out)
    return merged


def load_server_network(host: str) -> dict[str, Any]:
    net_path = OC_ROOT / "servers" / host / "network.yaml"
    if not net_path.is_file():
        raise RuntimeError(f"Server network file not found: {net_path}")
    defaults_path = OC_ROOT / "servers" / "_defaults.yaml"
    defaults = yaml.safe_load(defaults_path.read_text()) or {} if defaults_path.is_file() else {}
    host_cfg = yaml.safe_load(net_path.read_text()) or {}

    merged: dict[str, Any] = {}
    if "version" in defaults or "version" in host_cfg:
        merged["version"] = host_cfg.get("version", defaults.get("version"))
    if "ignore_service_checks" in host_cfg:
        merged["ignore_service_checks"] = host_cfg["ignore_service_checks"]
    if "dns" in defaults or "dns" in host_cfg:
        dns_host = host_cfg.get("dns") or {}
        dns_def = defaults.get("dns") or {}
        dns_out: dict[str, Any] = {}
        if "hostname" in dns_host:
            dns_out["hostname"] = dns_host["hostname"]
        for k, v in dns_def.items():
            dns_out[k] = dns_host.get(k, v)
        for k, v in dns_host.items():
            dns_out.setdefault(k, v)
        merged["dns"] = dns_out
    if "time" in defaults or "time" in host_cfg:
        merged["time"] = {**(defaults.get("time") or {}), **(host_cfg.get("time") or {})}
    if "interfaces" in host_cfg or "interfaces" in defaults:
        merged["interfaces"] = _merge_named_list(defaults.get("interfaces") or [], host_cfg.get("interfaces") or [])
    if "vlans" in host_cfg or "vlans" in defaults:
        merged["vlans"] = _merge_named_list(defaults.get("vlans") or [], host_cfg.get("vlans") or [])
    for k, v in host_cfg.items():
        merged.setdefault(k, v)
    return merged


def cmd_bootstrap_image(args: argparse.Namespace) -> int:
    net_cfg = load_server_network(args.host)
    try:
        cert_pem = find_client_certs()[0].read_text()
    except RuntimeError:
        if not args.print_seed:
            raise
        cert_pem = "<local-incus-client-cert-pem>"
    payload = {"type": "raw", "architecture": "x86_64", "channel": args.channel, "seeds": {"install": {"version": "1", "force_install": True, "force_reboot": False, "target": {"bus": "nvme"}}, "applications": {"version": "1", "applications": [{"name": "incus"}]}, "incus": {"version": "1", "apply_defaults": True, "preseed": {"certificates": [{"name": "homelab-admin", "type": "client", "description": "Admin workstation Incus client certificate", "certificate": cert_pem}]}}, "network": net_cfg}}
    if args.print_seed:
        print(json.dumps(payload, indent=2))
        return 0
    out_path = pathlib.Path(args.output or (pathlib.Path(tempfile.gettempdir()) / f"incusos-bootstrap-{args.host}.img")).expanduser().resolve()
    request_customizer_image(payload, out_path, f"bootstrap raw image for {args.host}")
    return 0


def cmd_image(args: argparse.Namespace) -> int:
    cli, seed, out = oc_cli(args.cli_path), pathlib.Path(args.seed).expanduser().resolve(), pathlib.Path(args.output).expanduser().resolve()
    cert_pem = find_client_certs()[0].read_text()
    sec = yaml.safe_load(run(cli, "system", "security", "show", capture=True).stdout) or {}
    certs = list(sec.get("trusted_tls_client_certificates") or [])
    if cert_pem.strip() not in {c.strip() for c in certs}:
        sec["trusted_tls_client_certificates"] = [*certs, cert_pem]
        run(cli, "system", "security", "edit", stdin=yaml.safe_dump(sec, sort_keys=False))

    def list_tokens() -> list[dict[str, Any]]:
        return oc_json(cli, "provisioning", "token", "list") or []

    tok = next((t for t in list_tokens() if t.get("description") == args.token_description and (t.get("uses_remaining") or 0) >= 1), None)
    if tok is None:
        run(cli, "provisioning", "token", "add", "--uses", str(args.uses), "--description", args.token_description)
        tok = next((t for t in list_tokens() if t.get("description") == args.token_description), None)
        if tok is None:
            raise RuntimeError(f"Token '{args.token_description}' not found after creation.")
    with tempfile.TemporaryDirectory(prefix="oc-img-") as tmp_dir:
        tmp_img = pathlib.Path(tmp_dir) / "raw.download"
        run(cli, "provisioning", "token", "get-image", str(tok["uuid"]), str(tmp_img), str(seed), "--type", "raw", "--architecture", "x86_64", "--application", "incus")
        unpack_gz(tmp_img, out)
    print(f"Prepared bare-metal image at {out} ({out.stat().st_size / (1024 * 1024):.1f} MiB).")
    return 0


def cmd_configure(args: argparse.Namespace) -> int:
    cli = oc_cli(args.cli_path)
    servers = oc_json(cli, "provisioning", "server", "list") or []
    configured = {p.name for p in (OC_ROOT / "servers").iterdir() if p.is_dir()} if (OC_ROOT / "servers").is_dir() else set()
    server = args.server or (args.host if any(s.get("name") == args.host for s in servers) else None)
    if not server:
        cands = [s["name"] for s in servers if s.get("server_type") != "operations-center" and s.get("name") not in configured]
        if len(cands) != 1:
            raise RuntimeError(f"Expected 1 unconfigured onboarded server, found {cands}; pass --server.")
        server = cands[0]
    if server != args.host:
        run(cli, "provisioning", "server", "rename", server, args.host)
    net_cfg = load_server_network(args.host)
    net_cfg.pop("version", None)
    try:
        proc = run(cli, "provisioning", "server", "system", "network", "edit", args.host, stdin=yaml.safe_dump({"config": {"confirmation_timeout": "5m", **net_cfg}}, sort_keys=False), capture=True, check=False, timeout=45)
        if proc.returncode != 0 and not any(t in (proc.stderr or proc.stdout or "").lower() for t in ("eof", "reset", "timeout", "deadline", "broken pipe", "refused", "closed", "unreachable", "context canceled")):
            raise RuntimeError(f"Network edit failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
    except subprocess.TimeoutExpired:
        print("Network edit timed out waiting on old IP; polling Operations Center...")
    expected_ips = {urllib.parse.urlsplit(args.address if "://" in args.address else f"//{args.address}").hostname or ""} if args.address else {str(ipaddress.ip_interface(str(a)).ip) for v in (net_cfg.get("vlans") or []) for a in (v.get("addresses") or [])}
    conn_url = poll_until(args.wait_timeout, f"{args.host} connection_url in {sorted(expected_ips)}", lambda: u if (urllib.parse.urlsplit(u := ((oc_json(cli, "provisioning", "server", "show", args.host) or {}).get("connection_url") or "")).hostname or "") in expected_ips else None)
    poll_until(60, f"network confirm on {args.host}", lambda: True if (r := run(cli, "provisioning", "server", "os", "system", "network", "confirm", f"{args.host}:", capture=True, check=False)).returncode == 0 or "no network configuration is pending" in (r.stderr or "").lower() else None)
    print(f"Confirmed VLAN 99 network on {args.host} ({conn_url}).")
    save_recovery_keys(cli, args.host, INCUS_ROOT / "recovery" / f"{args.host}.sops.yaml", verify_trusted=True)
    return 0


COMMANDS: list[tuple[str, Any, list[tuple[str, dict[str, Any]]]]] = [
    ("cli", cmd_cli, [("--version", {"default": "v0.12.0"}), ("--install-path", {"default": "~/.local/bin/operations-center"}), ("--config-dir", {"default": "~/Library/Application Support/operations-center"})]),
    ("vm", cmd_vm, [("--remote", {"default": "control"}), ("--project", {"default": "underlay"}), ("--target", {}), ("--bridge", {"default": "lan0"}), ("--cli-path", {}), ("--wait-timeout", {"type": int, "default": 600})]),
    ("save-recovery", cmd_save_recovery, [("--hostname", {"default": "operations-center"}), ("--output", {"default": str(INCUS_ROOT / "recovery" / "operations-center.sops.yaml")}), ("--cli-path", {})]),
    ("bootstrap-image", cmd_bootstrap_image, [("--host", {"required": True}), ("--output", {}), ("--channel", {"default": "stable"}), ("--print-seed", {"action": "store_true"})]),
    ("image", cmd_image, [("--cli-path", {}), ("--seed", {"default": str(OC_ROOT / "seeds" / "bare-metal-nvme.yaml")}), ("--output", {"default": str(pathlib.Path(tempfile.gettempdir()) / "incusos-oc-bare-metal-nvme.img")}), ("--token-description", {"default": "homelab-bare-metal"}), ("--uses", {"type": int, "default": 10})]),
    ("configure", cmd_configure, [("--host", {"required": True}), ("--server", {}), ("--address", {}), ("--cli-path", {}), ("--wait-timeout", {"type": int, "default": 300})]),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Operations Center CLI, cold-start images, and IncusOS servers.")
    sub = parser.add_subparsers(dest="command", required=True)
    handlers = {}
    for name, fn, opts in COMMANDS:
        sp = sub.add_parser(name)
        for flag, kwargs in opts:
            sp.add_argument(flag, **kwargs)
        handlers[name] = fn
    try:
        args = parser.parse_args(argv)
        return handlers[args.command](args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
