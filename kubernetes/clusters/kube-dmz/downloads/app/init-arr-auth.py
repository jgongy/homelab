#!/usr/bin/env python3
"""Unlock *arr first-visit Forms setup in config.xml when the Users table is empty."""

from __future__ import annotations

import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

AUTH_METHOD_RE = re.compile(r"(<AuthenticationMethod>)([^<]*)(</AuthenticationMethod>)")


def atomic_write(path: Path, content: str, mode: int = 0o600) -> None:
    """Atomically write file contents with explicit permissions and fsync."""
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


def count_users(db_path: Path) -> int:
    """Return existing user row count, defaulting to 0 when uninitialized."""
    if not db_path.exists():
        return 0
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute("SELECT COUNT(*) FROM Users").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def main() -> int:
    """Reset AuthenticationMethod to None once when no local Users exist yet."""
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} <path-to-app-db>")

    db_path = Path(sys.argv[1])
    config_path = db_path.parent / "config.xml"
    if not config_path.exists():
        print(f"{config_path} does not exist yet; skipping auth reset.")
        return 0

    raw = config_path.read_text(encoding="utf-8")
    match = AUTH_METHOD_RE.search(raw)
    if match is None:
        print(f"No <AuthenticationMethod> tag in {config_path}; skipping.")
        return 0

    current = match.group(2).strip()
    if current in ("", "None", "External"):
        print(f"{config_path} already uses AuthenticationMethod={current or 'unset'}; keeping.")
        return 0

    users = count_users(db_path)
    if users > 0:
        print(f"Found {users} user(s) in {db_path.name}; keeping AuthenticationMethod={current}.")
        return 0

    updated = AUTH_METHOD_RE.sub(r"\g<1>None\g<3>", raw, count=1)
    atomic_write(config_path, updated, mode=0o600)
    print(f"Reset {config_path} AuthenticationMethod from {current} to None for first-visit setup.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
