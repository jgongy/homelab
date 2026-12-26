#!/usr/bin/env python3
"""Combine system CA bundle, Homelab Root CA, and optional extra CA PEM files."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

SYSTEM_CA = Path("/etc/ssl/certs/ca-certificates.crt")
HOMELAB_CA = Path("/etc/homelab-ca/ca.crt")
OUTPUT_CA = Path("/etc/ssl/custom/ca-certificates.crt")


def read_pem(path: Path, label: str) -> str:
    """Validate and return stripped PEM certificate text."""
    pem = path.read_text(encoding="utf-8").strip()
    if "BEGIN CERTIFICATE" not in pem:
        raise RuntimeError(f"Invalid {label} PEM certificate: {path}")
    return pem


def main() -> int:
    """Read system, Homelab, and extra CA certificates and atomically write combined bundle."""
    system_pem = SYSTEM_CA.read_text(encoding="utf-8").strip()
    if not system_pem:
        raise RuntimeError(f"System CA bundle is empty: {SYSTEM_CA}")

    sections = [system_pem, f"# Homelab Root CA\n{read_pem(HOMELAB_CA, 'Homelab CA')}"]
    for extra in sys.argv[1:]:
        extra_path = Path(extra)
        sections.append(f"# Extra CA ({extra_path.name})\n{read_pem(extra_path, extra_path.name)}")

    combined = "\n\n".join(sections) + "\n"
    OUTPUT_CA.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ca.", dir=str(OUTPUT_CA.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(combined)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, OUTPUT_CA)
    finally:
        tmp_path.unlink(missing_ok=True)

    print(f"Wrote combined CA bundle ({len(sections)} sources) to {OUTPUT_CA}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
