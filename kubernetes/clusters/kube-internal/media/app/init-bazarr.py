#!/usr/bin/env python3
"""Seed and sync Bazarr config.yaml API key without overwriting existing user settings."""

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


def sync_apikey(raw: str, apikey: str) -> str:
    """Update only auth.apikey in an existing Bazarr YAML configuration."""
    lines = raw.splitlines(keepends=True)
    out: list[str] = []
    in_auth = False
    auth_found = False
    replaced = False

    for line in lines:
        stripped = line.strip()
        is_top = bool(line) and not line[0].isspace() and stripped and not stripped.startswith("#")
        if is_top:
            if in_auth and not replaced:
                out.append(f"  apikey: {apikey}\n")
                replaced = True
            in_auth = bool(re.match(r"^auth\s*:", line))
            if in_auth:
                auth_found = True
            out.append(line)
            continue

        if in_auth and not replaced and re.match(r"^[ \t]+apikey\s*:", line):
            indent = re.match(r"^([ \t]+)", line).group(1)
            newline = "\n" if line.endswith("\n") else ""
            out.append(f"{indent}apikey: {apikey}{newline}")
            replaced = True
            continue

        out.append(line)

    if in_auth and not replaced:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(f"  apikey: {apikey}\n")
        replaced = True
    elif not auth_found:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out.append(f"auth:\n  apikey: {apikey}\n")

    return "".join(out)


def main() -> int:
    """Create initial Bazarr config or synchronize its auth.apikey."""
    apikey = API_KEY_PATH.read_text(encoding="utf-8").strip()
    if not apikey:
        raise RuntimeError(f"Empty Bazarr API key at {API_KEY_PATH}")

    if not CONFIG_PATH.exists():
        atomic_write(CONFIG_PATH, DEFAULT_CONFIG.format(apikey=apikey), mode=0o600)
        print(f"Initialized Bazarr configuration at {CONFIG_PATH}.")
        return 0

    existing = CONFIG_PATH.read_text(encoding="utf-8")
    updated = sync_apikey(existing, apikey)
    if updated != existing:
        atomic_write(CONFIG_PATH, updated, mode=0o600)
        print(f"Synchronized Bazarr auth.apikey in {CONFIG_PATH}.")
    else:
        print(f"Bazarr configuration already up to date at {CONFIG_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
