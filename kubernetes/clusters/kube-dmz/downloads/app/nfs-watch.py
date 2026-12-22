#!/usr/bin/env python3
"""Watch NFS-Ganesha .nfs-epoch files and exit with NFS_REMOUNT_REQUIRED if they rotate or fail."""

from __future__ import annotations

from pathlib import Path
import sys
import time

TERMINATION_LOG = Path("/dev/termination-log")
MARKER = "NFS_REMOUNT_REQUIRED\n"


def trigger_remount(reason: str) -> int:
    """Record termination marker for nfs-remount-controller and fail closed."""
    print(reason, file=sys.stderr, flush=True)
    try:
        TERMINATION_LOG.write_text(MARKER, encoding="utf-8")
    except OSError:
        pass
    return 1


def read_initial_epochs(paths: list[Path]) -> dict[Path, str]:
    """Wait briefly for initial .nfs-epoch visibility on startup and record baseline UUIDs."""
    epochs: dict[Path, str] = {}
    deadline = time.monotonic() + 30.0
    while True:
        last_err: Exception | None = None
        for path in paths:
            if path in epochs:
                continue
            try:
                val = path.read_text(encoding="utf-8").strip()
                if not val:
                    raise OSError(f"Empty epoch file: {path}")
                epochs[path] = val
            except OSError as exc:
                last_err = exc
        if len(epochs) == len(paths):
            return epochs
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for initial NFS epochs: {last_err}")
        time.sleep(2)


def main() -> int:
    """Poll configured .nfs-epoch paths every 5s and fail on ESTALE or epoch change."""
    if len(sys.argv) < 2:
        print("Usage: nfs-watch.py <epoch-path> [<epoch-path>...]", file=sys.stderr)
        return 2

    paths = [Path(arg) for arg in sys.argv[1:]]
    initial = read_initial_epochs(paths)
    print(f"Watching {len(paths)} NFS epoch marker(s).", flush=True)

    while True:
        time.sleep(5)
        for path, expected in initial.items():
            try:
                current = path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                return trigger_remount(f"NFS epoch read error on {path}: {exc}")
            if current != expected:
                return trigger_remount(f"NFS epoch rotated on {path} ({expected} -> {current}).")


if __name__ == "__main__":
    raise SystemExit(main())
