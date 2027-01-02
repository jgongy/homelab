#!/usr/bin/env python3
"""Initialize Pulp storage directories, database migrations, and admin account without spawning shells."""

from __future__ import annotations

import os
from pathlib import Path
import time


def ensure_directories() -> None:
    """Create required writable runtime directories under /var/lib/pulp."""
    base = Path("/var/lib/pulp")
    for subdir in ("media", "tmp", "assets", "scripts"):
        (base / subdir).mkdir(parents=True, exist_ok=True)


def wait_for_postgres() -> None:
    """Block until PostgreSQL accepts connections via Django ORM."""
    from django.db import connection, utils

    for attempt in range(1, 61):
        try:
            connection.ensure_connection()
            print(f"PostgreSQL reachable on attempt {attempt}", flush=True)
            return
        except utils.OperationalError as exc:
            print(f"Waiting for PostgreSQL (attempt {attempt}/60): {exc}", flush=True)
            if attempt < 60:
                time.sleep(3)

    raise RuntimeError("PostgreSQL did not become reachable after 60 attempts")


def _ensure_user(
    username: str,
    password: str,
    *,
    is_superuser: bool,
    is_staff: bool,
    label: str,
) -> None:
    """Create or reconcile a Django user with the desired flags and password."""
    from django.contrib.auth import get_user_model

    user_model = get_user_model()
    user, created = user_model.objects.get_or_create(
        username=username,
        defaults={"is_superuser": is_superuser, "is_staff": is_staff, "is_active": True},
    )
    dirty = False
    if user.is_superuser != is_superuser or user.is_staff != is_staff or not user.is_active:
        user.is_superuser = is_superuser
        user.is_staff = is_staff
        user.is_active = True
        dirty = True
    if created or not user.check_password(password):
        user.set_password(password)
        dirty = True
    if dirty:
        user.save()
        action = "Created" if created else "Updated"
        print(f"{action} {label} credentials", flush=True)
    else:
        print(f"{label} credentials already up to date", flush=True)


def ensure_admin_password() -> None:
    """Create or reconcile the Django admin user from mounted Secret without printing secrets."""
    password = Path("/run/secrets/pulp-admin/password").read_text(encoding="utf-8").strip()
    if not password:
        raise RuntimeError("Mounted Pulp admin password file is empty")
    _ensure_user("admin", password, is_superuser=True, is_staff=True, label="Pulp admin user")


def ensure_reader_user() -> None:
    """Create or reconcile the non-staff read-only Django user from mounted Secret."""
    username = Path("/run/secrets/pulp-artifacts-reader/username").read_text(encoding="utf-8").strip()
    password = Path("/run/secrets/pulp-artifacts-reader/password").read_text(encoding="utf-8").strip()
    if not username or not password:
        raise RuntimeError("Mounted Pulp reader credentials file is empty")
    _ensure_user(username, password, is_superuser=False, is_staff=False, label=f"Pulp reader user {username}")


def main() -> int:
    """Run idempotent Pulp storage, migration, and admin initialization."""
    ensure_directories()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pulpcore.app.settings")

    import django
    from django.core.management import call_command

    django.setup()
    wait_for_postgres()
    call_command("migrate", interactive=False)
    print("Completed Pulp database migrations", flush=True)
    ensure_admin_password()
    ensure_reader_user()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
