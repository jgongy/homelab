#!/usr/bin/env python3
"""Seed and sync Bazarr config.yaml API key, OIDC, trusted proxy, embedded subtitles, and Jellyfin settings."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.request

CONFIG_PATH = Path("/config/config/config.yaml")
API_KEY_PATH = Path("/run/secrets/bazarr-api/api_key")
JELLYFIN_API_KEY_PATH = Path("/run/secrets/jellyfin-api/api_key")
EMBEDDED_SUBTITLES_PROVIDER = "embeddedsubtitles"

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


def read_yaml_list(raw: str, section: str, key: str) -> list[str] | None:
    """Read a simple YAML string list under a top-level section without external YAML libraries."""
    lines = raw.splitlines()
    in_section = False
    collecting = False
    key_indent = 0
    items: list[str] = []

    for line in lines:
        stripped = line.strip()
        is_top = bool(line) and not line[0].isspace() and stripped and not stripped.startswith("#")
        if is_top:
            if collecting:
                return items
            in_section = bool(re.match(rf"^{re.escape(section)}\s*:", line))
            continue

        if not in_section or not stripped or stripped.startswith("#"):
            continue

        cur_indent = len(line) - len(line.lstrip(" \t"))
        if collecting:
            if cur_indent > key_indent or (cur_indent == key_indent and stripped.startswith("-")):
                if stripped.startswith("-"):
                    item = stripped[1:].strip()
                    if len(item) >= 2 and item[0] == item[-1] and item[0] in ("'", '"'):
                        item = item[1:-1]
                    if item:
                        items.append(item)
                continue
            return items

        m = re.match(rf"^([ \t]+){re.escape(key)}\s*:(.*)$", line)
        if m:
            key_indent = len(m.group(1))
            rest = m.group(2).strip()
            if rest.startswith("[") and rest.endswith("]"):
                inner = rest[1:-1].strip()
                if not inner:
                    return []
                parsed: list[str] = []
                for part in inner.split(","):
                    val = part.strip()
                    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                        val = val[1:-1]
                    if val:
                        parsed.append(val)
                return parsed
            if not rest or rest.startswith("#"):
                collecting = True
            else:
                return [rest]

    if collecting:
        return items
    return None


def ensure_list_item(raw: str, section: str, key: str, item: str) -> str:
    """Ensure item is present in a YAML list under section.key while preserving existing entries."""
    existing = read_yaml_list(raw, section, key)
    if existing is not None and item in existing:
        return raw
    merged = [*(existing or []), item]
    return sync_section(raw, section, {key: merged})


def discover_jellyfin_libraries(
    url: str,
    api_key: str,
    *,
    retries: int = 1,
    delay_seconds: float = 5.0,
) -> tuple[list[str], list[str], list[str], list[str]] | None:
    """Query Jellyfin /Library/VirtualFolders directly (bypassing proxies) to resolve library names and IDs."""
    endpoint = f"{url.rstrip('/')}/Library/VirtualFolders"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers = {
        "Authorization": (
            'MediaBrowser Client="BazarrInit", Device="BazarrInit", '
            f'DeviceId="bazarr-init", Version="1.0", Token="{api_key}"'
        ),
        "Accept": "application/json",
    }
    last_error: Exception | None = None
    attempts = max(1, retries)
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(endpoint, headers=headers)
            with opener.open(req, timeout=5) as resp:
                folders = json.loads(resp.read().decode("utf-8"))
            if not isinstance(folders, list):
                raise ValueError(f"Unexpected VirtualFolders payload type: {type(folders).__name__}")

            movie_names: list[str] = []
            movie_ids: list[str] = []
            series_names: list[str] = []
            series_ids: list[str] = []
            for folder in folders:
                if not isinstance(folder, dict):
                    continue
                ctype = str(folder.get("CollectionType") or "").lower()
                name = str(folder.get("Name") or "").strip()
                item_id = str(folder.get("ItemId") or "").strip()
                if not (name and item_id):
                    continue
                if ctype == "movies":
                    movie_names.append(name)
                    movie_ids.append(item_id)
                elif ctype == "tvshows":
                    series_names.append(name)
                    series_ids.append(item_id)
            return movie_names, movie_ids, series_names, series_ids
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(delay_seconds)

    print(f"Warning: could not discover Jellyfin libraries from {endpoint} ({last_error}); preserving existing IDs.")
    return None


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def sync_config(
    raw: str,
    *,
    auth_updates: dict[str, str | list[str]],
    trusted_proxies: list[str],
    jellyfin_url: str,
    jellyfin_api_key: str,
) -> str:
    """Apply all declarative Bazarr auth, proxy, embedded-subtitle, and Jellyfin updates."""
    general_updates: dict[str, str | list[str]] = {
        "use_embedded_subs": "false",
        "movie_default_enabled": "true",
        "movie_default_profile": "1",
        "serie_default_enabled": "true",
        "serie_default_profile": "1",
    }
    if trusted_proxies:
        general_updates["trusted_proxy"] = trusted_proxies
    if jellyfin_url and jellyfin_api_key:
        general_updates["use_jellyfin"] = "true"

    updated = sync_section(raw, "auth", auth_updates)
    updated = sync_section(updated, "general", general_updates)
    updated = ensure_list_item(updated, "general", "enabled_providers", EMBEDDED_SUBTITLES_PROVIDER)
    updated = sync_section(
        updated,
        "embeddedsubtitles",
        {
            "prefer_embedded": "true",
            "hi_fallback": "true",
            "timeout": "3600",
        },
    )

    if jellyfin_url and jellyfin_api_key:
        jellyfin_updates: dict[str, str | list[str]] = {
            "url": jellyfin_url,
            "apikey": jellyfin_api_key,
            "update_movie_library": "true",
            "update_series_library": "true",
            "refresh_method": "immediate",
        }
        existing_movie_ids = read_yaml_list(updated, "jellyfin", "movie_library_ids") or []
        existing_series_ids = read_yaml_list(updated, "jellyfin", "series_library_ids") or []
        retries = 6 if not (existing_movie_ids and existing_series_ids) else 1
        discovered = discover_jellyfin_libraries(jellyfin_url, jellyfin_api_key, retries=retries)
        if discovered is not None:
            movie_names, movie_ids, series_names, series_ids = discovered
            if movie_ids:
                jellyfin_updates["movie_library"] = movie_names
                jellyfin_updates["movie_library_ids"] = movie_ids
            if series_ids:
                jellyfin_updates["series_library"] = series_names
                jellyfin_updates["series_library_ids"] = series_ids
        updated = sync_section(updated, "jellyfin", jellyfin_updates)

    return updated


def main() -> int:
    """Create initial Bazarr config or synchronize auth, proxy, embedded-subtitle, and Jellyfin settings."""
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
    jellyfin_url = os.environ.get("BAZARR_JELLYFIN_URL", "").strip()
    jellyfin_api_key = ""
    if jellyfin_url and JELLYFIN_API_KEY_PATH.is_file():
        jellyfin_api_key = JELLYFIN_API_KEY_PATH.read_text(encoding="utf-8").strip()
        if not jellyfin_api_key:
            raise RuntimeError(f"Empty Jellyfin API key at {JELLYFIN_API_KEY_PATH}")

    if not CONFIG_PATH.exists():
        content = sync_config(
            DEFAULT_CONFIG.format(apikey=apikey),
            auth_updates=auth_updates,
            trusted_proxies=trusted_proxies,
            jellyfin_url=jellyfin_url,
            jellyfin_api_key=jellyfin_api_key,
        )
        atomic_write(CONFIG_PATH, content, mode=0o600)
        print(f"Initialized Bazarr configuration at {CONFIG_PATH}.")
        return 0

    existing = CONFIG_PATH.read_text(encoding="utf-8")
    updated = sync_config(
        existing,
        auth_updates=auth_updates,
        trusted_proxies=trusted_proxies,
        jellyfin_url=jellyfin_url,
        jellyfin_api_key=jellyfin_api_key,
    )

    if updated != existing:
        atomic_write(CONFIG_PATH, updated, mode=0o600)
        print(f"Synchronized Bazarr configuration in {CONFIG_PATH}.")
    else:
        print(f"Bazarr configuration already up to date at {CONFIG_PATH}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
