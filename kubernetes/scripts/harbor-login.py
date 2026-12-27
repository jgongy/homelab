#!/usr/bin/env python3
"""Fetch Harbor robot pull credentials from Kubernetes and update OCI auth.json."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = "harbor.platform.kube.internal.jackie.gg"
DEFAULT_USERNAME = "robot$artifacts-pull"
DEFAULT_NAMESPACE = "harbor"
DEFAULT_SECRET_NAME = "harbor-artifacts-pull"
DEFAULT_SECRET_KEY = "password"
DEFAULT_CA_FILE = REPO_ROOT / "ca-cert" / "root" / "ca.crt"
DEFAULT_AUTH_FILE = Path.home() / ".config" / "containers" / "auth.json"
DEFAULT_VERIFY_REPO = "artifacts/rightsizing-bot"


def _sanitize_error(message: str, secrets: tuple[str, ...] = ()) -> str:
    """Scrub secret values before including an exception message in output."""
    sanitized = message
    for secret in secrets:
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def parse_bearer_challenge(header: str) -> dict[str, str]:
    """Parse RFC 6750 Bearer challenge parameters from WWW-Authenticate."""
    stripped = header.strip()
    if not stripped.lower().startswith("bearer "):
        return {}
    return dict(re.findall(r'([A-Za-z0-9_]+)="([^"]*)"', stripped[7:]))


def fetch_secret_password(namespace: str, secret_name: str, secret_key: str) -> str:
    """Read and base64-decode a secret key using kubectl without logging sensitive output."""
    cmd = [
        "kubectl",
        "-n",
        namespace,
        "get",
        "secret",
        secret_name,
        "-o",
        f"jsonpath={{.data.{secret_key}}}",
    ]
    result = subprocess.run(cmd, text=True, capture_output=True)
    if result.returncode != 0:
        err = (result.stderr or "").strip()
        raise RuntimeError(
            f"kubectl failed reading {namespace}/{secret_name} (exit {result.returncode}): {err}"
        )
    encoded = result.stdout.strip()
    if not encoded:
        raise RuntimeError(
            f"Secret {namespace}/{secret_name} has an empty or missing key {secret_key!r}."
        )
    try:
        password = base64.b64decode(encoded, validate=True).decode("utf-8").rstrip("\r\n")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise RuntimeError(
            f"Failed to base64-decode key {secret_key!r} from {namespace}/{secret_name}."
        ) from exc
    if not password:
        raise RuntimeError(
            f"Decoded key {secret_key!r} in {namespace}/{secret_name} is empty."
        )
    return password


def verify_harbor_credentials(
    registry: str,
    username: str,
    password: str,
    ca_file: Path,
    verify_repo: str = DEFAULT_VERIFY_REPO,
) -> None:
    """Verify Harbor OCI /v2/ Bearer token authentication over TLS."""
    if not ca_file.is_file():
        raise RuntimeError(f"CA certificate not found: {ca_file}")
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.load_verify_locations(cafile=str(ca_file))
    v2_url = f"https://{registry}/v2/"
    basic_raw = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    secrets = (password, basic_raw)

    challenge_header = ""
    try:
        with urllib.request.urlopen(urllib.request.Request(v2_url, method="GET"), context=ssl_ctx, timeout=15) as resp:
            if resp.status == 200:
                return
            raise RuntimeError(f"Unexpected HTTP {resp.status} from {v2_url}.")
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise RuntimeError(
                f"Registry probe to {v2_url} failed with HTTP {exc.code}."
            ) from exc
        challenge_header = exc.headers.get("WWW-Authenticate", "")
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Failed connecting to {v2_url}: {_sanitize_error(str(exc), secrets)}"
        ) from exc

    params = parse_bearer_challenge(challenge_header)
    realm = params.get("realm")
    if not realm:
        raise RuntimeError(
            f"Missing Bearer challenge realm from {v2_url} (WWW-Authenticate present={bool(challenge_header)})."
        )

    parsed_realm = urllib.parse.urlsplit(realm)
    if parsed_realm.scheme != "https":
        raise RuntimeError(f"Refusing non-HTTPS Harbor token realm scheme {parsed_realm.scheme!r}.")

    query = urllib.parse.parse_qsl(parsed_realm.query, keep_blank_values=True)
    if params.get("service"):
        query.append(("service", params["service"]))
    if verify_repo:
        query.append(("scope", f"repository:{verify_repo}:pull"))
    token_url = urllib.parse.urlunsplit(
        (
            parsed_realm.scheme,
            parsed_realm.netloc,
            parsed_realm.path,
            urllib.parse.urlencode(query),
            "",
        )
    )

    token_req = urllib.request.Request(
        token_url,
        headers={"Authorization": f"Basic {basic_raw}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(token_req, context=ssl_ctx, timeout=15) as token_resp:
            if token_resp.status != 200:
                raise RuntimeError(
                    f"Harbor token endpoint returned HTTP {token_resp.status}."
                )
            token_payload = json.loads(token_resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"Harbor token exchange rejected credentials with HTTP {exc.code}."
        ) from exc
    except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(
            f"Harbor token exchange failed: {_sanitize_error(str(exc), secrets)}"
        ) from exc

    bearer_token = token_payload.get("token") or token_payload.get("access_token")
    if not isinstance(bearer_token, str) or not bearer_token:
        raise RuntimeError("Harbor token endpoint returned a response without a token.")
    secrets = (password, basic_raw, bearer_token)

    verify_req = urllib.request.Request(
        v2_url,
        headers={"Authorization": f"Bearer {bearer_token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(verify_req, context=ssl_ctx, timeout=15) as verify_resp:
            if verify_resp.status != 200:
                raise RuntimeError(
                    f"Registry /v2/ verification failed with HTTP {verify_resp.status}."
                )
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"Registry /v2/ verification rejected Bearer token with HTTP {exc.code}."
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Registry /v2/ verification failed: {_sanitize_error(str(exc), secrets)}"
        ) from exc


def write_auth_file(auth_file: Path, registry: str, username: str, password: str) -> None:
    """Merge registry Basic credentials into OCI auth.json with 0600 permissions atomically."""
    data: dict[str, object] = {}
    if auth_file.exists():
        raw = auth_file.read_text(encoding="utf-8")
        if raw.strip():
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Existing auth file is not valid JSON: {auth_file}") from exc
            if not isinstance(loaded, dict):
                raise RuntimeError(f"Existing auth file root must be a JSON object: {auth_file}")
            data = loaded

    auths = data.get("auths")
    if auths is None:
        auths = {}
    elif not isinstance(auths, dict):
        raise RuntimeError(f"Existing auth file 'auths' field must be an object: {auth_file}")

    encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    updated_auths = dict(auths)
    updated_auths[registry] = {"auth": encoded}
    data["auths"] = updated_auths

    auth_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(auth_file.parent, 0o700)

    fd, tmp_name = tempfile.mkstemp(prefix=".auth.", suffix=".json.tmp", dir=str(auth_file.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, auth_file)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", default=DEFAULT_REGISTRY, help="Harbor OCI registry hostname.")
    parser.add_argument("--username", default=DEFAULT_USERNAME, help="Harbor robot account username.")
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE, help="Kubernetes namespace of Harbor pull secret.")
    parser.add_argument("--secret-name", default=DEFAULT_SECRET_NAME, help="Kubernetes Secret name.")
    parser.add_argument("--secret-key", default=DEFAULT_SECRET_KEY, help="Key inside Kubernetes Secret data.")
    parser.add_argument("--ca-file", type=Path, default=DEFAULT_CA_FILE, help="CA certificate path for TLS.")
    parser.add_argument("--auth-file", type=Path, default=DEFAULT_AUTH_FILE, help="Target OCI auth.json path.")
    parser.add_argument("--verify-repo", default=DEFAULT_VERIFY_REPO, help="Repository scope for /v2/ verification.")
    parser.add_argument("--skip-verify", action="store_true", help="Skip Harbor /v2/ verification before writing.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Fetch Harbor pull credentials, verify them unless skipped, and write auth.json."""
    args = parse_args(argv)
    try:
        password = fetch_secret_password(args.namespace, args.secret_name, args.secret_key)
        if not args.skip_verify:
            verify_harbor_credentials(
                registry=args.registry,
                username=args.username,
                password=password,
                ca_file=args.ca_file,
                verify_repo=args.verify_repo,
            )
        write_auth_file(args.auth_file, args.registry, args.username, password)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Updated OCI pull credentials for {args.registry} in {args.auth_file}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
