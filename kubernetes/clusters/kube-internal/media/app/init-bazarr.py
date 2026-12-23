#!/usr/bin/env python3
"""Seed and sync Bazarr config.yaml API key, OIDC, and trusted proxy settings."""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile

CONFIG_PATH = Path("/config/config/config.yaml")
API_KEY_PATH = Path("/run/secrets/bazarr-api/api_key")

DEFAULT_CONFIG = """analytics:
  enabled: false
auth:
  apikey: {apikey}
  type: null
general:
  auto_update: false
  ip: '::'
  port: 6767
"""


def atomic_write(path: Path, content: str, mode: int = 0o600) -> None:
    """Atomically write file contents with explicit mode and fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def format_yaml_entry(indent: str, key: str, value: str | list[str]) -> str:
    """Format a scalar or list YAML key-value entry with consistent indentation."""
    if isinstance(value, list):
        if not value:
            return f"{indent}{key}: []\n"
        items = "".join(f"{indent}- {item}\n" for item in value)
        return f"{indent}{key}:\n{items}"
    return f"{indent}{key}: {value}\n"


def sync_section(raw: str, section: str, updates: dict[str, str | list[str]]) -> str:
    """Update or insert specific keys under a top-level YAML section without touching other keys."""
    lines = raw.splitlines(keepends=True)
    out: list[str] = []
    in_section = False
    section_found = False
    seen: set[str] = set()
    section_indent = "  "
    skip_list_indent: int | None = None

    for line in lines:
        stripped = line.strip()
        is_top = bool(line) and not line[0].isspace() and stripped and not stripped.startswith("#")

        if skip_list_indent is not None:
            if not is_top and stripped:
                cur_indent = len(line) - len(line.lstrip(" \t"))
                if cur_indent > skip_list_indent or (
                    cur_indent == skip_list_indent and stripped.startswith("-")
                ):
                    continue
            skip_list_indent = None

        if is_top:
            if in_section:
                for key, value in updates.items():
                    if key not in seen:
                        out.append(format_yaml_entry(section_indent, key, value))
                        seen.add(key)
            in_section = bool(re.match(rf"^{re.escape(section)}\s*:", line))
            if in_section:
                section_found = True
            out.append(line)
            continue

        if in_section:
            matched = False
            for key, value in updates.items():
                m = re.match(rf"^([ \t]+){re.escape(key)}\s*:(.*)$", line)
                if m:
                    section_indent = m.group(1)
                    if key not in seen:
                        out.append(format_yaml_entry(section_indent, key, value))
                        seen.add(key)
                    # Skip any existing indented sequence items under this key.
                    rest = m.group(2).strip()
                    if not rest or rest.startswith("#"):
                        skip_list_indent = len(section_indent)
                    matched = True
                    break
            if matched:
                continue

        out.append(line)

    if in_section:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        for key, value in updates.items():
            if key not in seen:
                out.append(format_yaml_entry(section_indent, key, value))
                seen.add(key)
    elif not section_found:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(f"{section}:\n")
        for key, value in updates.items():
            out.append(format_yaml_entry(section_indent, key, value))

    return "".join(out)


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def main() -> int:
    """Create initial Bazarr config or synchronize auth and trusted proxy settings."""
    apikey = API_KEY_PATH.read_text(encoding="utf-8").strip()
    if not apikey:
        raise RuntimeError(f"Empty Bazarr API key at {API_KEY_PATH}")

    auth_updates: dict[str, str | list[str]] = {"apikey": apikey}
    oidc_issuer = os.environ.get("BAZARR_OIDC_ISSUER", "").strip()
    if oidc_issuer:
        oidc_redirect_uri = os.environ.get("BAZARR_OIDC_REDIRECT_URI", "").strip()
        oidc_client_id = os.environ.get("BAZARR_OIDC_CLIENT_ID", "").strip()
        oidc_secret_file = os.environ.get("BAZARR_OIDC_CLIENT_SECRET_FILE", "").strip()
        oidc_subjects = _split_csv(os.environ.get("BAZARR_OIDC_ALLOWED_SUBJECTS", ""))
        if not (oidc_redirect_uri and oidc_client_id and oidc_secret_file and oidc_subjects):
            raise RuntimeError("Incomplete BAZARR_OIDC_* environment variables")
        auth_updates.update(
            {
                "type": "oidc",
                "oidc_issuer": oidc_issuer,
                "oidc_client_id": oidc_client_id,
                "oidc_client_secret_file": oidc_secret_file,
                "oidc_redirect_uri": oidc_redirect_uri,
                "oidc_allowed_subjects": oidc_subjects,
            }
        )

    trusted_proxies = _split_csv(os.environ.get("BAZARR_TRUSTED_PROXY", ""))

    if not CONFIG_PATH.exists():
        content = DEFAULT_CONFIG.format(apikey=apikey)
        content = sync_section(content, "auth", auth_updates)
        if trusted_proxies:
            content = sync_section(content, "general", {"trusted_proxy": trusted_proxies})
        atomic_write(CONFIG_PATH, content, mode=0o600)
        print(f"Initialized Bazarr configuration at {CONFIG_PATH}.")
        return 0

    existing = CONFIG_PATH.read_text(encoding="utf-8")
    updated = sync_section(existing, "auth", auth_updates)
    if trusted_proxies:
        updated = sync_section(updated, "general", {"trusted_proxy": trusted_proxies})

    if updated != existing:
        atomic_write(CONFIG_PATH, updated, mode=0o600)
        print(f"Synchronized Bazarr configuration in {CONFIG_PATH}.")
    else:
        print(f"Bazarr configuration already up to date at {CONFIG_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
