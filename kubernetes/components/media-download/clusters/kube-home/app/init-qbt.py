#!/usr/bin/env python3
"""Initialize qBittorrent directories, INI settings, PBKDF2 password, and categories."""

from __future__ import annotations

import base64
import configparser
import hashlib
import json
import os
from pathlib import Path
import tempfile

CONFIG_DIR = Path("/config/qBittorrent")
CONF_PATH = CONFIG_DIR / "qBittorrent.conf"
PW_HASH_STAMP = CONFIG_DIR / ".webui_pw_sha256"
CATEGORIES_PATH = CONFIG_DIR / "categories.json"
LOG_LINK = CONFIG_DIR / "logs" / "qbittorrent.log"
LOCK_FILE = CONFIG_DIR / "lockfile"

SERVER_DOMAINS = (
    "qbittorrent.home.homelab.tenants.platform.kube.internal.jackie.gg;"
    "qbittorrent.media-download.svc.cluster.local;"
    "qbittorrent.media-download.svc;"
    "localhost;"
    "::1"
)

REQUIRED_CATEGORIES = {
    "movies": {"save_path": "/torrents/complete/movies"},
    "tv": {"save_path": "/torrents/complete/tv"},
    "misc": {"save_path": "/torrents/complete/misc"},
    "imported": {
        "download_path": None,
        "inactive_seeding_time_limit": -1,
        "ratio_limit": -1,
        "save_path": "/torrents/complete/imported",
        "seeding_time_limit": -1,
        "share_limit_action": "Default",
        "share_limits_mode": "Default",
    },
}


def atomic_write_text(target: Path, content: str, mode: int = 0o644) -> None:
    """Atomically write UTF-8 text via a same-directory temporary file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    finally:
        tmp_path.unlink(missing_ok=True)


def qbt_pbkdf2_value(password: str) -> str:
    """Format qBittorrent v4.2+/v5.x PBKDF2-HMAC-SHA512 password string."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, 100000, dklen=64)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f'"@ByteArray({salt_b64}:{dk_b64})"'


def ensure_directories_and_links() -> None:
    """Create required torrent/config directories, clean stale lockfile, link stdout log."""
    for directory in (
        Path("/torrents/incomplete"),
        Path("/torrents/complete/movies"),
        Path("/torrents/complete/tv"),
        Path("/torrents/complete/misc"),
        Path("/torrents/complete/Radarr"),
        Path("/torrents/complete/Sonarr"),
        Path("/torrents/complete/imported"),
        CONFIG_DIR / "logs",
    ):
        directory.mkdir(parents=True, exist_ok=True)

    LOCK_FILE.unlink(missing_ok=True)

    desired_target = "/proc/self/fd/1"
    if LOG_LINK.is_symlink():
        if os.readlink(LOG_LINK) != desired_target:
            LOG_LINK.unlink()
            os.symlink(desired_target, LOG_LINK)
    else:
        LOG_LINK.unlink(missing_ok=True)
        os.symlink(desired_target, LOG_LINK)


def sync_config(username: str, password: str, port: int, api_key: str = "") -> None:
    """Idempotently merge managed settings into qBittorrent.conf."""
    cfg = configparser.RawConfigParser(interpolation=None, strict=False)
    cfg.optionxform = str
    if CONF_PATH.exists():
        cfg.read(CONF_PATH, encoding="utf-8")

    for section in ("LegalNotice", "AutoRun", "BitTorrent", "Preferences", "WebUI"):
        if not cfg.has_section(section):
            cfg.add_section(section)

    cfg.set("LegalNotice", "Accepted", "true")
    cfg.set("AutoRun", "enabled", "false")
    cfg.set("AutoRun", "program", "")
    cfg.set("AutoRun", "OnTorrentAdded\\Enabled", "false")

    for key, val in (
        ("Session\\Interface", "tun0"),
        ("Session\\InterfaceName", "tun0"),
        ("Session\\Port", str(port)),
        ("Session\\DefaultSavePath", "/torrents/complete/"),
        ("Session\\TempPathEnabled", "true"),
        ("Session\\TempPath", "/torrents/incomplete/"),
        ("Session\\DisableAutoTMMByDefault", "false"),
        ("Session\\DisableAutoTMMTriggers\\CategorySavePathChanged", "false"),
        ("Session\\ResumeDataStorageType", "SQLite"),
        ("Session\\BTProtocol", "TCP"),
        ("Session\\HashingThreadsCount", "2"),
        ("Session\\DiskIOType", "SimplePreadPwrite"),
        ("Session\\DiskIOReadMode", "DisableOSCache"),
        ("Session\\DiskIOWriteMode", "EnableOSCache"),
    ):
        cfg.set("BitTorrent", key, val)

    for opt in list(cfg.options("Preferences")):
        if opt.startswith("WebUI\\"):
            cfg.remove_option("Preferences", opt)

    pw_sha = hashlib.sha256(password.encode("utf-8")).hexdigest()
    cached_sha = PW_HASH_STAMP.read_text(encoding="utf-8").strip() if PW_HASH_STAMP.exists() else ""
    existing_pbkdf2 = cfg.get("WebUI", "Password_PBKDF2", fallback="")
    if cached_sha != pw_sha or not existing_pbkdf2.startswith('"@ByteArray('):
        cfg.set("WebUI", "Password_PBKDF2", qbt_pbkdf2_value(password))
        atomic_write_text(PW_HASH_STAMP, f"{pw_sha}\n", mode=0o600)

    for key, val in (
        ("Connection\\Interface", "tun0"),
        ("Connection\\InterfaceName", "tun0"),
        ("Connection\\PortRangeMin", str(port)),
        ("Connection\\UPnP", "false"),
        ("General\\Locale", "en"),
        ("General\\UseRandomPort", "false"),
    ):
        cfg.set("Preferences", key, val)

    for key, val in (
        ("Address", "::"),
        ("Port", "8080"),
        ("Username", username),
        ("AuthSubnetWhitelistEnabled", "false"),
        ("LocalHostAuth", "true"),
        ("CSRFProtection", "true"),
        ("HostHeaderValidation", "true"),
        ("ServerDomains", f'"{SERVER_DOMAINS}"'),
        ("ReverseProxySupportEnabled", "true"),
        ("TrustedReverseProxiesList", '"fd00::/8;fd0d:5283:9200::/48"'),
        ("UseUPnP", "false"),
    ):
        cfg.set("WebUI", key, val)

    if api_key:
        cfg.set("WebUI", "APIKey", api_key)

    from io import StringIO

    buf = StringIO()
    cfg.write(buf, space_around_delimiters=False)
    atomic_write_text(CONF_PATH, buf.getvalue(), mode=0o640)


def sync_categories() -> None:
    """Ensure movies, tv, and misc categories exist without removing custom ones."""
    categories: dict[str, dict] = {}
    if CATEGORIES_PATH.exists():
        loaded = json.loads(CATEGORIES_PATH.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            categories = loaded
    for name, spec in REQUIRED_CATEGORIES.items():
        categories[name] = spec
    atomic_write_text(CATEGORIES_PATH, json.dumps(categories, indent=2, sort_keys=True) + "\n")


def main() -> int:
    """Load credentials, prepare filesystem state, and write qBittorrent config."""
    username_file = Path("/run/secrets/qbt-webui/username")
    username = username_file.read_text(encoding="utf-8").strip() if username_file.exists() else "admin"
    if not username:
        username = "admin"
    password = Path("/run/secrets/qbt-webui/password").read_text(encoding="utf-8").strip()
    if not password:
        raise ValueError("Empty qBittorrent WebUI password secret")

    api_key_file = Path("/run/secrets/qbt-webui/api_key")
    api_key = api_key_file.read_text(encoding="utf-8").strip() if api_key_file.exists() else ""
    if api_key and not (api_key.startswith("qbt_") and len(api_key) == 32):
        raise ValueError("Invalid qBittorrent WebUI API key format (expected qbt_ prefix and length 32)")

    raw_port = Path("/run/secrets/airvpn/forwarded_port").read_text(encoding="utf-8").strip()
    port = int(raw_port)
    if not (1 <= port <= 65535):
        raise ValueError(f"Invalid AirVPN forwarded port: {port}")

    ensure_directories_and_links()
    sync_config(username, password, port, api_key=api_key)
    sync_categories()
    print(f"Initialized qBittorrent config for user={username} tun0 port={port} api_key={'set' if api_key else 'unset'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
