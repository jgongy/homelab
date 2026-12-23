#!/usr/bin/env python3
"""Combine system CA bundle with the Homelab Root CA into a writable emptyDir bundle."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

SYSTEM_CA = Path("/etc/ssl/certs/ca-certificates.crt")
CUSTOM_CA = Path("/run/secrets/arr-sync-ca/ca.crt")
OUTPUT_CA = Path("/etc/ssl/custom/ca-certificates.crt")


def main() -> int:
    """Read system and Homelab CAs and atomically write combined PEM bundle."""
    system_pem = SYSTEM_CA.read_text(encoding="utf-8").strip()
    if not system_pem:
        raise RuntimeError(f"System CA bundle is empty: {SYSTEM_CA}")
    homelab_pem = CUSTOM_CA.read_text(encoding="utf-8").strip()
    if "BEGIN CERTIFICATE" not in homelab_pem:
        raise RuntimeError(f"Invalid Homelab CA certificate: {CUSTOM_CA}")

    OUTPUT_CA.parent.mkdir(parents=True, exist_ok=True)
    combined = f"{system_pem}\n\n# Homelab Root CA\n{homelab_pem}\n"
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

    print(f"Wrote combined CA bundle to {OUTPUT_CA}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
