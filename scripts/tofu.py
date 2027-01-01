#!/usr/bin/env python3
"""OpenTofu wrapper that injects OCI S3 state backend credentials and TF_ENCRYPTION."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
BACKEND_SOPS_PATH = REPO_ROOT / "opentofu" / "state-backend.sops.yaml"
OFFLINE_SUBCOMMANDS = frozenset({"fmt", "validate", "version", "help"})
REQUIRED_CONFIG_KEYS = (
    "namespace",
    "region",
    "bucket",
    "access_key_id",
    "secret_access_key",
    "encryption_passphrase",
)
PLAINTEXT_STATE_KEYS = ("resources", "outputs", "version", "terraform_version")


def _find_subcommand(args: list[str]) -> tuple[str | None, int | None]:
    """Return the OpenTofu subcommand name and index, skipping global flags."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if i + 1 < len(args):
                return args[i + 1], i + 1
            return None, None
        if arg == "-chdir":
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        return arg, i
    return None, None


def _is_offline_command(args: list[str], subcmd: str | None, subcmd_idx: int | None) -> bool:
    """Return True when the OpenTofu invocation needs neither state nor encryption."""
    if subcmd is None:
        return True
    if subcmd in OFFLINE_SUBCOMMANDS:
        return True
    if subcmd == "providers" and subcmd_idx is not None and subcmd_idx + 1 < len(args):
        return args[subcmd_idx + 1] == "lock"
    return False


def _load_backend_config() -> dict[str, str]:
    """Decrypt opentofu/state-backend.sops.yaml in memory and validate its keys."""
    if not BACKEND_SOPS_PATH.is_file():
        raise RuntimeError(f"Missing encrypted backend config: {BACKEND_SOPS_PATH}")

    proc = subprocess.run(
        ["sops", "-d", "--output-type", "json", str(BACKEND_SOPS_PATH)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "unknown sops error"
        raise RuntimeError(f"Failed to decrypt {BACKEND_SOPS_PATH}: {detail}")

    data = json.loads(proc.stdout)
    for key in REQUIRED_CONFIG_KEYS:
        val = data.get(key)
        if not isinstance(val, str) or not val:
            raise RuntimeError(f"Missing or empty key '{key}' in {BACKEND_SOPS_PATH}")
    return data


def _build_tf_encryption(passphrase: str, migrate_unencrypted: bool) -> str:
    """Render the HCL TF_ENCRYPTION configuration for strict or migration mode."""
    quoted_passphrase = json.dumps(passphrase)
    header = (
        'key_provider "pbkdf2" "oci_passphrase" {\n'
        f"  passphrase    = {quoted_passphrase}\n"
        "  key_length    = 32\n"
        "  iterations    = 600000\n"
        '  hash_function = "sha512"\n'
        "}\n"
        'method "aes_gcm" "oci_state" {\n'
        "  keys = key_provider.pbkdf2.oci_passphrase\n"
        "}\n"
    )
    if migrate_unencrypted:
        return (
            header
            + 'method "unencrypted" "migrate" {}\n'
            + "state {\n"
            + "  method = method.aes_gcm.oci_state\n"
            + "  fallback {\n"
            + "    method = method.unencrypted.migrate\n"
            + "  }\n"
            + "}\n"
            + "plan {\n"
            + "  method = method.aes_gcm.oci_state\n"
            + "  fallback {\n"
            + "    method = method.unencrypted.migrate\n"
            + "  }\n"
            + "}\n"
        )
    return (
        header
        + "state {\n"
        + "  method   = method.aes_gcm.oci_state\n"
        + "  enforced = true\n"
        + "}\n"
        + "plan {\n"
        + "  method   = method.aes_gcm.oci_state\n"
        + "  enforced = true\n"
        + "}\n"
    )


def _s3_endpoint(cfg: dict[str, str]) -> str:
    """Return the OCI Object Storage S3-compatible endpoint URL."""
    return f"https://{cfg['namespace']}.compat.objectstorage.{cfg['region']}.oraclecloud.com"


def _build_env(cfg: dict[str, str], migrate_unencrypted: bool) -> dict[str, str]:
    """Return child environment variables with S3 credentials and TF_ENCRYPTION."""
    env = os.environ.copy()
    if not env.get("INCUS_CONF"):
        for candidate in (
            pathlib.Path.home() / "Library" / "Application Support" / "incus",
            pathlib.Path.home() / ".config" / "incus",
        ):
            if candidate.is_dir():
                env["INCUS_CONF"] = str(candidate)
                break
    env["AWS_ACCESS_KEY_ID"] = cfg["access_key_id"]
    env["AWS_SECRET_ACCESS_KEY"] = cfg["secret_access_key"]
    env["AWS_REGION"] = cfg["region"]
    env["AWS_ENDPOINT_URL_S3"] = _s3_endpoint(cfg)
    env["AWS_REQUEST_CHECKSUM_CALCULATION"] = "when_required"
    env["AWS_RESPONSE_CHECKSUM_VALIDATION"] = "when_required"
    env["TF_ENCRYPTION"] = _build_tf_encryption(
        cfg["encryption_passphrase"],
        migrate_unencrypted=migrate_unencrypted,
    )
    return env


def _inject_init_backend_config(args: list[str], subcmd_idx: int, cfg: dict[str, str]) -> list[str]:
    """Inject -backend-config=bucket and -backend-config=region on tofu init."""
    if any(a == "-backend=false" for a in args[subcmd_idx + 1 :]):
        return args

    extra: list[str] = []
    if not any(a.startswith("-backend-config=bucket=") for a in args):
        extra.append(f"-backend-config=bucket={cfg['bucket']}")
    if not any(a.startswith("-backend-config=region=") for a in args):
        extra.append(f"-backend-config=region={cfg['region']}")
    if not extra:
        return args
    return args[: subcmd_idx + 1] + extra + args[subcmd_idx + 1 :]


def _sign(key: bytes, msg: str) -> bytes:
    """Return HMAC-SHA256 digest bytes."""
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _verify_remote_encrypted(object_key: str) -> int:
    """Fetch remote state via AWS SigV4 and verify it is client-side encrypted."""
    cfg = _load_backend_config()
    host = f"{cfg['namespace']}.compat.objectstorage.{cfg['region']}.oraclecloud.com"
    normalized_key = object_key.lstrip("/")
    encoded_path = "/" + urllib.parse.quote(f"{cfg['bucket']}/{normalized_key}", safe="/~")
    url = f"https://{host}{encoded_path}"

    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(b"").hexdigest()

    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = (
        f"GET\n{encoded_path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
    )

    credential_scope = f"{date_stamp}/{cfg['region']}/s3/aws4_request"
    string_to_sign = (
        "AWS4-HMAC-SHA256\n"
        f"{amz_date}\n"
        f"{credential_scope}\n"
        + hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    )

    k_date = _sign(("AWS4" + cfg["secret_access_key"]).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, cfg["region"])
    k_service = _sign(k_region, "s3")
    k_signing = _sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={cfg['access_key_id']}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Host": host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
            "Authorization": auth_header,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status != 200:
                print(f"ERROR {normalized_key}: unexpected HTTP {resp.status}", file=sys.stderr)
                return 1
            body = resp.read()
    except urllib.error.HTTPError as exc:
        print(f"ERROR {normalized_key}: HTTP {exc.code} {exc.reason}", file=sys.stderr)
        return 1

    try:
        doc = json.loads(body)
    except json.JSONDecodeError as exc:
        print(f"ERROR {normalized_key}: invalid JSON ({exc})", file=sys.stderr)
        return 1

    if not isinstance(doc, dict):
        print(f"ERROR {normalized_key}: remote object is not a JSON object", file=sys.stderr)
        return 1

    leaked = [k for k in PLAINTEXT_STATE_KEYS if k in doc]
    if leaked:
        print(
            f"ERROR {normalized_key}: found plaintext state keys {leaked}",
            file=sys.stderr,
        )
        return 1

    encrypted_data = doc.get("encrypted_data")
    encryption_version = doc.get("encryption_version")
    meta = doc.get("meta")
    if (
        not isinstance(encrypted_data, str)
        or not encrypted_data
        or not encryption_version
        or not isinstance(meta, dict)
        or "key_provider.pbkdf2.oci_passphrase" not in meta
    ):
        print(
            f"ERROR {normalized_key}: missing OpenTofu PBKDF2/AES-GCM encryption envelope",
            file=sys.stderr,
        )
        return 1

    print(
        f"OK {normalized_key}: {len(body)} bytes, encryption_version={encryption_version}"
    )
    return 0


def main(argv: list[str]) -> int:
    """Parse wrapper flags and run verification or OpenTofu with backend config."""
    migrate_unencrypted = False
    verify_key: str | None = None
    tofu_args: list[str] = []

    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--migrate-unencrypted":
            migrate_unencrypted = True
            i += 1
        elif arg == "--verify-remote-encrypted":
            if i + 1 >= len(argv):
                print("ERROR: --verify-remote-encrypted requires <object-key>", file=sys.stderr)
                return 2
            verify_key = argv[i + 1]
            i += 2
        else:
            tofu_args.append(arg)
            i += 1

    if verify_key is not None:
        if tofu_args:
            print(
                f"ERROR: unexpected arguments with --verify-remote-encrypted: {tofu_args}",
                file=sys.stderr,
            )
            return 2
        return _verify_remote_encrypted(verify_key)

    subcmd, subcmd_idx = _find_subcommand(tofu_args)
    if _is_offline_command(tofu_args, subcmd, subcmd_idx):
        return subprocess.run(["tofu", *tofu_args]).returncode

    cfg = _load_backend_config()
    env = _build_env(cfg, migrate_unencrypted=migrate_unencrypted)
    final_args = tofu_args
    if subcmd == "init" and subcmd_idx is not None:
        final_args = _inject_init_backend_config(tofu_args, subcmd_idx, cfg)

    return subprocess.run(["tofu", *final_args], env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
