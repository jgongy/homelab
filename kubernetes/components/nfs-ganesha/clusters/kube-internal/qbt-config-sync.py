#!/usr/bin/env python3
"""Atomic S3 backup and restore helper for NFS-Ganesha qbt-config."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
from pathlib import Path
import signal
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request

EXCLUDED_TOP_LEVEL = {"lost+found", ".nfs-epoch"}


def s3_config() -> tuple[str, str, str, str, str, str, Path, Path, int]:
    """Load configuration from environment variables."""
    endpoint = os.environ.get(
        "S3_ENDPOINT", "http://seaweedfs-s3.seaweedfs.svc.cluster.local:8333"
    ).rstrip("/")
    bucket = os.environ.get("S3_BUCKET", "backups")
    key = os.environ.get("S3_KEY", "qbt-config/latest.tar.gz").lstrip("/")
    region = os.environ.get("S3_REGION", "us-east-1")
    access_key = os.environ["ACCESS_KEY"]
    secret_key = os.environ["SECRET_KEY"]
    data_dir = Path(os.environ.get("DATA_DIR", "/exports/qbt-config"))
    staging_path = Path(os.environ.get("STAGING_PATH", "/tmp/qbt-config.tar.gz"))
    interval = int(os.environ.get("BACKUP_INTERVAL_SECONDS", "300"))
    return endpoint, bucket, key, region, access_key, secret_key, data_dir, staging_path, interval


def _sign(key: bytes, msg: str) -> bytes:
    """Compute HMAC-SHA256 digest."""
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    """Derive AWS SigV4 signing key."""
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


def s3_request(
    method: str,
    endpoint: str,
    bucket: str,
    key: str,
    region: str,
    access_key: str,
    secret_key: str,
    body: bytes = b"",
) -> tuple[int, bytes]:
    """Perform a SigV4-signed path-style S3 HTTP request without logging credentials."""
    host = endpoint.split("://", 1)[1].split("/", 1)[0]
    path = f"/{bucket}/{key}"
    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()

    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [method, path, "", canonical_headers, signed_headers, payload_hash]
    )
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signing_key = _signing_key(secret_key, date_stamp, region, "s3")
    signature = hmac.new(
        signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    auth = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    req = urllib.request.Request(
        f"{endpoint}{path}",
        data=body if method == "PUT" else None,
        method=method,
        headers={
            "Host": host,
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
            "Authorization": auth,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def iter_entries(data_dir: Path) -> list[tuple[Path, str, bool]]:
    """Return sorted relative entries excluding top-level lost+found and .nfs-epoch."""
    entries: list[tuple[Path, str, bool]] = []
    if not data_dir.exists():
        return entries

    for root, dirnames, filenames in os.walk(data_dir, followlinks=False):
        root_path = Path(root)
        is_root = root_path == data_dir
        dirnames[:] = sorted(
            d for d in dirnames if not (is_root and d in EXCLUDED_TOP_LEVEL)
        )
        filtered_files = sorted(
            f for f in filenames if not (is_root and f in EXCLUDED_TOP_LEVEL)
        )
        for name in dirnames:
            full = root_path / name
            if full.is_symlink():
                continue
            rel = full.relative_to(data_dir).as_posix()
            entries.append((full, rel, True))
        for name in filtered_files:
            full = root_path / name
            if full.is_symlink():
                continue
            rel = full.relative_to(data_dir).as_posix()
            entries.append((full, rel, False))
    return entries


def compute_fingerprint(data_dir: Path) -> str | None:
    """Return a SHA-256 fingerprint of non-excluded entries, or None when empty."""
    entries = iter_entries(data_dir)
    if not entries:
        return None

    hasher = hashlib.sha256()
    for full, rel, is_dir in entries:
        try:
            st = full.lstat()
        except FileNotFoundError:
            continue
        hasher.update(f"{rel}|{int(is_dir)}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8"))
    return hasher.hexdigest()


def restore() -> int:
    """Restore qbt-config from S3 if an archive exists; fail closed on transient errors."""
    (
        endpoint,
        bucket,
        key,
        region,
        access_key,
        secret_key,
        data_dir,
        staging_path,
        _,
    ) = s3_config()
    data_dir.mkdir(parents=True, exist_ok=True)
    staging_path.parent.mkdir(parents=True, exist_ok=True)

    max_attempts = 24
    for attempt in range(1, max_attempts + 1):
        try:
            status, payload = s3_request(
                "GET", endpoint, bucket, key, region, access_key, secret_key
            )
            if status == 404:
                print("No existing qbt-config backup found in S3; starting fresh.")
                return 0
            if status == 200:
                staging_path.write_bytes(payload)
                try:
                    with tarfile.open(staging_path, "r:gz") as tar:
                        all_members = tar.getmembers()
                        members = [m for m in all_members if not (m.issym() or m.islnk())]
                        skipped = len(all_members) - len(members)
                        if skipped:
                            print(f"Skipping {skipped} link member(s) during qbt-config restore.")
                        tar.extractall(path=data_dir, members=members, filter="data")
                finally:
                    staging_path.unlink(missing_ok=True)
                print(f"Restored qbt-config from s3://{bucket}/{key} ({len(payload)} bytes).")
                return 0
            print(
                f"Attempt {attempt}/{max_attempts}: unexpected S3 GET status {status}.",
                file=sys.stderr,
            )
        except (urllib.error.URLError, TimeoutError, OSError, tarfile.TarError) as exc:
            print(
                f"Attempt {attempt}/{max_attempts}: S3 restore failed: {exc}",
                file=sys.stderr,
            )
        if attempt < max_attempts:
            time.sleep(5)

    print("Exhausted retries restoring qbt-config from S3.", file=sys.stderr)
    return 1


def backup_once(last_fp: str | None) -> str | None:
    """Upload qbt-config tarball to S3 if non-empty and changed."""
    (
        endpoint,
        bucket,
        key,
        region,
        access_key,
        secret_key,
        data_dir,
        staging_path,
        _,
    ) = s3_config()
    fp = compute_fingerprint(data_dir)
    if fp is None or fp == last_fp:
        return last_fp

    staging_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(staging_path, "w:gz") as tar:
            for full, rel, _ in iter_entries(data_dir):
                try:
                    tar.add(full, arcname=rel, recursive=False)
                except FileNotFoundError:
                    continue
        payload = staging_path.read_bytes()
    finally:
        staging_path.unlink(missing_ok=True)

    try:
        status, _ = s3_request(
            "PUT", endpoint, bucket, key, region, access_key, secret_key, body=payload
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"S3 PUT failed ({exc}); keeping previous checkpoint.", file=sys.stderr)
        return last_fp

    if status not in (200, 201):
        print(f"S3 PUT failed with status {status}; keeping previous checkpoint.", file=sys.stderr)
        return last_fp

    print(f"Backed up qbt-config to s3://{bucket}/{key} ({len(payload)} bytes).")
    return fp


def watch() -> int:
    """Periodically back up qbt-config changes and flush once on SIGTERM."""
    _, _, _, _, _, _, data_dir, _, interval = s3_config()
    stop_event = threading.Event()

    def handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    last_fp = compute_fingerprint(data_dir)
    print(f"Watching {data_dir} every {interval}s (initial_present={last_fp is not None}).")

    while not stop_event.wait(interval):
        last_fp = backup_once(last_fp)

    print("Received shutdown signal; flushing final qbt-config backup check.")
    backup_once(last_fp)
    return 0


def main() -> int:
    """CLI entrypoint supporting restore and watch subcommands."""
    if len(sys.argv) != 2 or sys.argv[1] not in ("restore", "watch"):
        print("Usage: qbt-config-sync.py <restore|watch>", file=sys.stderr)
        return 2
    return restore() if sys.argv[1] == "restore" else watch()


if __name__ == "__main__":
    raise SystemExit(main())
