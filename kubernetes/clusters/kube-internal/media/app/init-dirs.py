#!/usr/bin/env python3
"""Create required persistent directories and optional marker files cleanly."""

from __future__ import annotations

import argparse
from pathlib import Path


def parse_args() -> argparse.Namespace:
    """Parse directory paths and optional marker files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dirs", nargs="+", help="Directory paths to create.")
    parser.add_argument("--touch", action="append", default=[], help="Marker file path to create if absent.")
    parser.add_argument("--rm", action="append", default=[], help="Stale marker file path to remove if present.")
    return parser.parse_args()


def main() -> int:
    """Ensure directories and marker files match desired state."""
    args = parse_args()
    for raw_dir in args.dirs:
        Path(raw_dir).mkdir(parents=True, exist_ok=True)
    for raw_touch in args.touch:
        path = Path(raw_touch)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
    for raw_rm in args.rm:
        Path(raw_rm).unlink(missing_ok=True)
    print(f"Ensured {len(args.dirs)} dir(s), {len(args.touch)} marker(s), removed {len(args.rm)} stale file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
