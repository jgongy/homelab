#!/usr/bin/env python3
"""Declaratively reconcile Pulp 3 APT mirrors and SHA-256-pinned curated file repositories."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid

CHUNK_SIZE = 65536
CRATES_IO_SOURCE = "registry+https://github.com/rust-lang/crates.io-index"
DEFAULT_CARGO_CONTENT_ORIGIN = "https://pulp.platform.kube.internal.jackie.gg/pulp/content"
DEFAULT_CRATES_IO_API = "https://crates.io/api/v1/crates"
DEFAULT_CRATES_INDEX_BASE = "https://index.crates.io"
DEFAULT_CRATES_DOWNLOAD_BASE = "https://static.crates.io/crates"
DEFAULT_COOLOFF_DAYS = 7


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from ConfigMap env vars and mounted Secret files."""

    api_base: str
    admin_username: str
    admin_password: str
    repos_config_path: Path
    extra_repos_url: str
    extra_repos_username_path: str
    extra_repos_password_path: str
    sync_mode: str
    skip_existing_deb_sync: bool
    enable_content_guard: bool
    content_guard_reader_user: str
    ready_attempts: int
    ready_interval_seconds: int
    task_timeout_seconds: int


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def read_secret(path: str) -> str:
    """Read a trimmed secret value from a mounted file."""
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value:
        raise RuntimeError(f"Secret file is empty: {path}")
    return value


def parse_bool_env(name: str, default: bool = False) -> bool:
    """Parse an optional boolean environment variable."""
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise RuntimeError(f"Invalid boolean value for {name}: {raw!r}")


def load_config() -> Config:
    """Load runtime configuration from environment variables and mounted secrets."""
    sync_mode = (os.environ.get("SYNC_MODE", "all").strip().lower() or "all")
    if sync_mode not in ("all", "files", "deb", "cargo"):
        raise RuntimeError(f"Invalid SYNC_MODE {sync_mode!r}: expected all, files, deb, or cargo")
    return Config(
        api_base=require_env("PULP_API_BASE").rstrip("/"),
        admin_username=read_secret(require_env("ADMIN_USERNAME_PATH")),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        repos_config_path=Path(require_env("REPOS_CONFIG_PATH")),
        extra_repos_url=os.environ.get("EXTRA_REPOS_URL", "").strip(),
        extra_repos_username_path=os.environ.get("EXTRA_REPOS_USERNAME_PATH", "").strip(),
        extra_repos_password_path=os.environ.get("EXTRA_REPOS_PASSWORD_PATH", "").strip(),
        sync_mode=sync_mode,
        skip_existing_deb_sync=parse_bool_env("SKIP_EXISTING_DEB_SYNC", False),
        enable_content_guard=parse_bool_env("ENABLE_CONTENT_GUARD", False),
        content_guard_reader_user=os.environ.get("CONTENT_GUARD_READER_USER", "artifacts-reader").strip()
        or "artifacts-reader",
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
        task_timeout_seconds=int(require_env("TASK_TIMEOUT_SECONDS")),
    )


class PulpClient:
    """Minimal stdlib HTTP JSON and streaming upload client for Pulp 3 REST API."""

    def __init__(self, base_url: str, username: str, password: str, task_timeout_seconds: int) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"
        self.task_timeout_seconds = task_timeout_seconds

    def _build_url(self, path_or_url: str) -> str:
        if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
            return path_or_url
        if path_or_url.startswith("/"):
            return f"{self.base_url}{path_or_url}"
        return f"{self.base_url}/{path_or_url}"

    def request(
        self,
        method: str,
        path_or_url: str,
        payload: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> dict | list | None:
        """Send an HTTP JSON request to Pulp and return parsed JSON or None."""
        url = self._build_url(path_or_url)
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = self.auth_header
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Pulp {method} {path_or_url} failed ({exc.code}): {body}") from exc

    def wait_task(self, task_href: str) -> dict:
        """Poll a Pulp async task until completion or failure."""
        deadline = time.monotonic() + self.task_timeout_seconds
        while True:
            task = self.request("GET", task_href)
            if not isinstance(task, dict):
                raise RuntimeError(f"Unexpected task response for {task_href}: {task}")
            state = task.get("state")
            if state == "completed":
                return task
            if state in ("failed", "canceled", "skipped"):
                err = task.get("error")
                raise RuntimeError(f"Pulp task {task_href} ended in state={state}: {err}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Timed out waiting for Pulp task {task_href} (last state={state})")
            time.sleep(2)

    def wait_if_async(self, response: dict | list | None) -> dict | list | None:
        """Wait for the task if Pulp returned a 202 async task payload."""
        if isinstance(response, dict) and "task" in response:
            return self.wait_task(str(response["task"]))
        return response

    def list_paginated(self, path: str) -> list[dict]:
        """Collect all result objects across paginated Pulp list responses."""
        items: list[dict] = []
        next_url: str | None = path
        while next_url:
            page = self.request("GET", next_url)
            if not isinstance(page, dict):
                raise RuntimeError(f"Unexpected list response for {next_url}: {page}")
            items.extend(page.get("results") or [])
            raw_next = page.get("next")
            next_url = str(raw_next) if raw_next else None
        return items

    def get_by_name(self, endpoint: str, name: str) -> dict | None:
        """Look up a single named Pulp resource by exact name."""
        encoded = urllib.parse.quote(name, safe="")
        results = self.list_paginated(f"{endpoint}?name={encoded}")
        return results[0] if results else None

    def ensure_resource(self, endpoint: str, name: str, desired: dict) -> tuple[dict, bool]:
        """Idempotently create or PATCH a named Pulp resource and return (object, changed)."""
        existing = self.get_by_name(endpoint, name)
        if existing is None:
            resp = self.request("POST", endpoint, desired)
            res = self.wait_if_async(resp)
            if isinstance(res, dict) and "created_resources" in res:
                created_href = res["created_resources"][0]
                fetched = self.request("GET", created_href)
                assert isinstance(fetched, dict)
                return fetched, True
            assert isinstance(res, dict)
            return res, True

        diff = {k: v for k, v in desired.items() if existing.get(k) != v}
        if not diff:
            return existing, False

        href = str(existing["pulp_href"])
        resp = self.request("PATCH", href, diff)
        self.wait_if_async(resp)
        refreshed = self.request("GET", href)
        assert isinstance(refreshed, dict)
        return refreshed, True

    def upload_artifact_stream(self, file_path: Path, filename: str, expected_sha256: str) -> str:
        """Stream a verified file from disk to /pulp/api/v3/artifacts/ and return its pulp_href."""
        boundary = f"pulp-{uuid.uuid4().hex}"
        safe_name = filename.replace('"', "")
        file_size = file_path.stat().st_size

        part_sha = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="sha256"\r\n\r\n'
            f"{expected_sha256}\r\n"
        ).encode("utf-8")
        part_file_hdr = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        closing = f"\r\n--{boundary}--\r\n".encode("utf-8")
        content_length = len(part_sha) + len(part_file_hdr) + file_size + len(closing)

        parsed = urllib.parse.urlsplit(self.base_url)
        host = parsed.hostname
        if not host:
            raise RuntimeError(f"Invalid PULP_API_BASE: {self.base_url}")
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        conn = conn_cls(host, port, timeout=180)
        try:
            conn.putrequest("POST", "/pulp/api/v3/artifacts/")
            conn.putheader("Authorization", self.auth_header)
            conn.putheader("Accept", "application/json")
            conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            conn.putheader("Content-Length", str(content_length))
            conn.endheaders()
            conn.send(part_sha)
            conn.send(part_file_hdr)
            with file_path.open("rb") as fh:
                while True:
                    chunk = fh.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    conn.send(chunk)
            conn.send(closing)

            resp = conn.getresponse()
            body = resp.read().decode("utf-8", errors="replace").strip()
            if resp.status not in (200, 201, 202):
                raise RuntimeError(f"Pulp artifact upload failed ({resp.status}): {body}")
            data = json.loads(body) if body else {}
            res = self.wait_if_async(data)
            if isinstance(res, dict) and "created_resources" in res:
                return str(res["created_resources"][0])
            assert isinstance(res, dict) and "pulp_href" in res
            return str(res["pulp_href"])
        finally:
            conn.close()


def wait_for_ready(client: PulpClient, cfg: Config) -> None:
    """Wait until Pulp API, DB, content app, and worker heartbeats are ready."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            status = client.request("GET", "/pulp/api/v3/status/", authenticated=False)
            if isinstance(status, dict):
                db_ok = (status.get("database_connection") or {}).get("connected") is True
                workers = len(status.get("online_workers") or [])
                content_apps = len(status.get("online_content_apps") or [])
                if db_ok and workers >= 1 and content_apps >= 1:
                    client.request("GET", "/pulp/api/v3/repositories/deb/apt/?limit=1")
                    print(
                        f"Pulp healthy on attempt {attempt} (workers={workers}, content_apps={content_apps})",
                        flush=True,
                    )
                    return
                last_error = f"db_ok={db_ok} workers={workers} content_apps={content_apps}"
            else:
                last_error = f"unexpected status response: {status}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Pulp did not become ready after {cfg.ready_attempts} attempts: {last_error}")


def ensure_content_guard(client: PulpClient, reader_user: str) -> str:
    """Idempotently reconcile the RBACContentGuard and assign download role to reader_user."""
    guard_obj, guard_changed = client.ensure_resource(
        "/pulp/api/v3/contentguards/core/rbac/",
        "artifacts-reader-guard",
        {"name": "artifacts-reader-guard"},
    )
    guard_href = str(guard_obj["pulp_href"])

    roles_resp = client.request("GET", f"{guard_href}list_roles/")
    roles = roles_resp.get("roles") or [] if isinstance(roles_resp, dict) else (
        roles_resp if isinstance(roles_resp, list) else []
    )
    downloader_role = "core.rbaccontentguard_downloader"
    has_role = any(
        str(entry.get("role") or "") == downloader_role and reader_user in (entry.get("users") or [])
        for entry in roles
        if isinstance(entry, dict)
    )
    if not has_role:
        client.request(
            "POST",
            f"{guard_href}add_role/",
            {"role": downloader_role, "users": [reader_user], "groups": []},
        )
        print(
            f"Granted {downloader_role} on {guard_href} to {reader_user} (guard_changed={guard_changed})",
            flush=True,
        )
    else:
        print(f"Verified {downloader_role} on {guard_href} for {reader_user}", flush=True)
    return guard_href


def reconcile_deb_repo(
    client: PulpClient,
    spec: dict,
    *,
    skip_existing_sync: bool = False,
    content_guard: str | None = None,
) -> None:
    """Reconcile an APT remote, repository, sync, verbatim publication, and distribution."""
    name = spec["name"]
    remote_payload = {
        "name": name,
        "url": spec["url"],
        "distributions": spec["distributions"],
        "components": spec["components"],
        "architectures": spec["architectures"],
        "policy": spec["policy"],
        "download_concurrency": spec["download_concurrency"],
        "sync_sources": False,
        "sync_udebs": False,
        "sync_installer": False,
    }
    remote_obj, remote_changed = client.ensure_resource("/pulp/api/v3/remotes/deb/apt/", name, remote_payload)
    remote_href = str(remote_obj["pulp_href"])

    repo_payload = {
        "name": name,
        "remote": remote_href,
        "retain_repo_versions": spec["retain_repo_versions"],
        "autopublish": False,
    }
    repo_obj, repo_changed = client.ensure_resource("/pulp/api/v3/repositories/deb/apt/", name, repo_payload)
    repo_href = str(repo_obj["pulp_href"])

    existing_latest = str(repo_obj.get("latest_version_href") or "")
    if (
        skip_existing_sync
        and not remote_changed
        and existing_latest
        and not existing_latest.rstrip("/").endswith("/versions/0")
    ):
        latest_version_href = existing_latest
        print(f"Skipping unchanged deb repo sync for {name} (version={latest_version_href})", flush=True)
    else:
        sync_resp = client.request("POST", f"{repo_href}sync/", {"remote": remote_href, "mirror": True, "optimize": True})
        client.wait_if_async(sync_resp)

        refreshed_repo = client.request("GET", repo_href)
        assert isinstance(refreshed_repo, dict)
        latest_version_href = str(refreshed_repo["latest_version_href"])

    ver_query = urllib.parse.quote(latest_version_href, safe="")
    pubs = client.list_paginated(f"/pulp/api/v3/publications/deb/verbatim/?repository_version={ver_query}")
    if pubs:
        pub_href = str(pubs[0]["pulp_href"])
    else:
        pub_resp = client.request(
            "POST",
            "/pulp/api/v3/publications/deb/verbatim/",
            {"repository_version": latest_version_href},
        )
        pub_task = client.wait_if_async(pub_resp)
        assert isinstance(pub_task, dict)
        pub_href = str((pub_task.get("created_resources") or [pub_task.get("pulp_href")])[0])

    dist_payload = {
        "name": name,
        "base_path": spec["base_path"],
        "publication": pub_href,
        "content_guard": content_guard,
    }
    _, dist_changed = client.ensure_resource("/pulp/api/v3/distributions/deb/apt/", name, dist_payload)
    print(
        f"Reconciled deb repo {name} (version={latest_version_href}, "
        f"remote_changed={remote_changed}, repo_changed={repo_changed}, dist_changed={dist_changed})",
        flush=True,
    )


def download_verified_file(url: str, expected_sha256: str) -> tuple[Path, str]:
    """Stream-download a URL to a temp file and verify its SHA-256 before returning."""
    tmp_dir = tempfile.gettempdir()
    fd, raw_path = tempfile.mkstemp(prefix="pulp-file-", dir=tmp_dir)
    os.close(fd)
    temp_path = Path(raw_path)
    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "homelab-pulp-bootstrap/1.0"})
        with urllib.request.urlopen(req, timeout=180) as resp, temp_path.open("wb") as out:
            while True:
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                hasher.update(chunk)
                out.write(chunk)
                total_bytes += len(chunk)
        actual_sha256 = hasher.hexdigest()
        if actual_sha256 != expected_sha256:
            raise RuntimeError(f"SHA-256 mismatch for {url}: expected {expected_sha256}, got {actual_sha256}")
        filename = Path(urllib.parse.urlsplit(url).path).name or "artifact.bin"
        print(f"Downloaded and verified {filename} ({total_bytes} bytes, sha256={actual_sha256})", flush=True)
        return temp_path, filename
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def ensure_file_content(client: PulpClient, relative_path: str, url: str, expected_sha256: str) -> str:
    """Return existing FileContent pulp_href or upload verified artifact and create FileContent."""
    rp_q = urllib.parse.quote(relative_path, safe="")
    sha_q = urllib.parse.quote(expected_sha256, safe="")
    existing_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?relative_path={rp_q}&sha256={sha_q}")
    if existing_units:
        return str(existing_units[0]["pulp_href"])

    artifacts = client.list_paginated(f"/pulp/api/v3/artifacts/?sha256={sha_q}")
    if artifacts:
        artifact_href = str(artifacts[0]["pulp_href"])
    else:
        temp_path, filename = download_verified_file(url, expected_sha256)
        try:
            artifact_href = client.upload_artifact_stream(temp_path, filename, expected_sha256)
        finally:
            temp_path.unlink(missing_ok=True)

    resp = client.request(
        "POST",
        "/pulp/api/v3/content/file/files/",
        {"artifact": artifact_href, "relative_path": relative_path},
    )
    res = client.wait_if_async(resp)
    if isinstance(res, dict):
        if "created_resources" in res and res["created_resources"]:
            return str(res["created_resources"][0])
        if "pulp_href" in res:
            return str(res["pulp_href"])

    created_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?relative_path={rp_q}&sha256={sha_q}")
    if not created_units:
        raise RuntimeError(f"FileContent created for {relative_path} could not be queried back")
    return str(created_units[0]["pulp_href"])


def ensure_inline_file_content(client: PulpClient, relative_path: str, payload: bytes) -> str:
    """Return existing FileContent pulp_href or upload inline bytes and create FileContent."""
    expected_sha256 = hashlib.sha256(payload).hexdigest()
    rp_q = urllib.parse.quote(relative_path, safe="")
    sha_q = urllib.parse.quote(expected_sha256, safe="")
    existing_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?relative_path={rp_q}&sha256={sha_q}")
    if existing_units:
        return str(existing_units[0]["pulp_href"])

    artifacts = client.list_paginated(f"/pulp/api/v3/artifacts/?sha256={sha_q}")
    if artifacts:
        artifact_href = str(artifacts[0]["pulp_href"])
    else:
        tmp_dir = tempfile.gettempdir()
        fd, raw_path = tempfile.mkstemp(prefix="pulp-inline-", dir=tmp_dir)
        os.close(fd)
        temp_path = Path(raw_path)
        try:
            temp_path.write_bytes(payload)
            filename = Path(relative_path).name or "artifact.bin"
            artifact_href = client.upload_artifact_stream(temp_path, filename, expected_sha256)
        finally:
            temp_path.unlink(missing_ok=True)

    resp = client.request(
        "POST",
        "/pulp/api/v3/content/file/files/",
        {"artifact": artifact_href, "relative_path": relative_path},
    )
    res = client.wait_if_async(resp)
    if isinstance(res, dict):
        if "created_resources" in res and res["created_resources"]:
            return str(res["created_resources"][0])
        if "pulp_href" in res:
            return str(res["pulp_href"])

    created_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?relative_path={rp_q}&sha256={sha_q}")
    if not created_units:
        raise RuntimeError(f"FileContent created for {relative_path} could not be queried back")
    return str(created_units[0]["pulp_href"])


def _url_origin(url: str) -> tuple[str, str]:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme.lower(), parsed.netloc.lower()


def _load_extra_auth_header(cfg: Config) -> str | None:
    if not cfg.extra_repos_username_path or not cfg.extra_repos_password_path:
        return None
    if not Path(cfg.extra_repos_username_path).exists() or not Path(cfg.extra_repos_password_path).exists():
        return None
    username = read_secret(cfg.extra_repos_username_path)
    password = read_secret(cfg.extra_repos_password_path)
    creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {creds}"


def fetch_url_bytes(
    url: str,
    *,
    auth_header: str | None = None,
    auth_origin: tuple[str, str] | None = None,
    accept: str | None = None,
    timeout: int = 60,
    max_attempts: int = 4,
) -> bytes:
    """Fetch URL bytes with retry/backoff and origin-scoped Basic Auth."""
    headers = {"User-Agent": "homelab-pulp-bootstrap/1.0"}
    if accept:
        headers["Accept"] = accept
    if auth_header and auth_origin and _url_origin(url) == auth_origin:
        headers["Authorization"] = auth_header

    req = urllib.request.Request(url, headers=headers)
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt >= max_attempts:
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = min(int(retry_after), 15) if retry_after and retry_after.isdigit() else 2 ** (attempt - 1)
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt >= max_attempts:
                raise
            time.sleep(2 ** (attempt - 1))
    raise RuntimeError(f"Unreachable retry loop for {url}")


def sparse_index_relpath(crate_name: str) -> str:
    """Return the Cargo sparse index relative path for a crate name."""
    n = crate_name.strip().lower()
    if not n:
        raise ValueError("Crate name cannot be empty")
    if len(n) == 1:
        return f"1/{n}"
    if len(n) == 2:
        return f"2/{n}"
    if len(n) == 3:
        return f"3/{n[0]}/{n}"
    return f"{n[:2]}/{n[2:4]}/{n}"


def parse_cargo_lock(lock_text: str) -> list[tuple[str, str, str]]:
    """Parse locked crates.io dependencies (name, version, sha256) from Cargo.lock."""
    doc = tomllib.loads(lock_text)
    packages = doc.get("package") or []
    seen: dict[tuple[str, str], str] = {}
    for pkg in packages:
        if not isinstance(pkg, dict):
            continue
        source = pkg.get("source")
        if not source:
            continue
        if source != CRATES_IO_SOURCE:
            raise RuntimeError(f"Unsupported Cargo dependency source for {pkg.get('name')!r}: {source!r}")
        name = str(pkg.get("name") or "").strip()
        version = str(pkg.get("version") or "").strip()
        checksum = str(pkg.get("checksum") or "").strip().lower()
        if not name or not version or len(checksum) != 64:
            raise RuntimeError(f"Incomplete Cargo.lock crate entry: {pkg!r}")
        prev = seen.get((name, version))
        if prev is not None and prev != checksum:
            raise RuntimeError(f"Conflicting checksums for {name} {version}: {prev} != {checksum}")
        seen[(name, version)] = checksum
    return sorted((name, version, checksum) for (name, version), checksum in seen.items())


def enforce_crate_cooloff(
    name: str,
    version: str,
    cooloff_days: int,
    *,
    api_base: str = DEFAULT_CRATES_IO_API,
    now: datetime | None = None,
    pacing_seconds: float = 0.15,
) -> None:
    """Verify a newly introduced crate version meets the publish-age cool-off window."""
    if cooloff_days <= 0:
        return
    if pacing_seconds > 0:
        time.sleep(pacing_seconds)
    url = f"{api_base.rstrip('/')}/{urllib.parse.quote(name, safe='')}/{urllib.parse.quote(version, safe='')}"
    payload = json.loads(fetch_url_bytes(url, accept="application/json").decode("utf-8"))
    ver_obj = payload.get("version") or {}
    created_raw = str(ver_obj.get("created_at") or "").strip()
    if not created_raw:
        raise RuntimeError(f"Missing created_at metadata for {name} {version} from {url}")
    if created_raw.endswith("Z"):
        created_raw = created_raw[:-1] + "+00:00"
    created_at = datetime.fromisoformat(created_raw)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    current_now = now or datetime.now(timezone.utc)
    if current_now - created_at < timedelta(days=cooloff_days):
        raise RuntimeError(
            f"Refusing to promote {name} {version}: published at {created_at.isoformat()}, "
            f"requires {cooloff_days}d cool-off"
        )


def build_filtered_sparse_index(
    name: str,
    locked_versions: set[str],
    *,
    index_base: str = DEFAULT_CRATES_INDEX_BASE,
) -> bytes:
    """Fetch crates.io sparse index entry and retain only locked versions."""
    rel = sparse_index_relpath(name)
    raw_lines = fetch_url_bytes(f"{index_base.rstrip('/')}/{rel}").decode("utf-8").splitlines()
    kept_by_ver: dict[str, str] = {}
    for raw in raw_lines:
        line = raw.strip()
        if not line:
            continue
        rec = json.loads(line)
        vers = str(rec.get("vers") or "")
        if vers in locked_versions and vers not in kept_by_ver:
            kept_by_ver[vers] = line
    missing = sorted(locked_versions - set(kept_by_ver))
    if missing:
        raise RuntimeError(f"Sparse index {rel} missing locked version(s): {', '.join(missing)}")
    ordered = [kept_by_ver[v] for v in sorted(kept_by_ver)]
    return ("\n".join(ordered) + "\n").encode("utf-8")


def _sync_file_units(
    client: PulpClient,
    name: str,
    base_path: str,
    retain_repo_versions: int,
    desired_href_fn: callable,
    *,
    content_guard: str | None = None,
) -> None:
    """Reconcile a FileRepository + FileDistribution using a unit-builder callback."""
    repo_payload = {
        "name": name,
        "retain_repo_versions": retain_repo_versions,
        "autopublish": True,
        "manifest": "PULP_MANIFEST",
    }
    repo_obj, repo_changed = client.ensure_resource("/pulp/api/v3/repositories/file/file/", name, repo_payload)
    repo_href = str(repo_obj["pulp_href"])
    latest_version_href = str(repo_obj["latest_version_href"])

    ver_q = urllib.parse.quote(latest_version_href, safe="")
    current_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?repository_version={ver_q}&limit=200")
    current_by_key = {
        (str(unit["relative_path"]), str(unit.get("sha256") or unit.get("digest"))): str(unit["pulp_href"])
        for unit in current_units
    }

    desired_by_key = desired_href_fn(current_by_key)
    to_add = [href for key, href in desired_by_key.items() if key not in current_by_key]
    to_remove = [href for key, href in current_by_key.items() if key not in desired_by_key]

    if to_add or to_remove:
        mod_resp = client.request(
            "POST",
            f"{repo_href}modify/",
            {"add_content_units": to_add, "remove_content_units": to_remove},
        )
        client.wait_if_async(mod_resp)
        refreshed_repo = client.request("GET", repo_href)
        assert isinstance(refreshed_repo, dict)
        latest_version_href = str(refreshed_repo["latest_version_href"])

    pub_q = urllib.parse.quote(latest_version_href, safe="")
    pubs = client.list_paginated(f"/pulp/api/v3/publications/file/file/?repository_version={pub_q}")
    if not pubs:
        pub_resp = client.request(
            "POST",
            "/pulp/api/v3/publications/file/file/",
            {"repository_version": latest_version_href},
        )
        client.wait_if_async(pub_resp)

    dist_payload = {
        "name": name,
        "base_path": base_path,
        "repository": repo_href,
        "content_guard": content_guard,
    }
    _, dist_changed = client.ensure_resource("/pulp/api/v3/distributions/file/file/", name, dist_payload)
    print(
        f"Reconciled file repo {name} (added={len(to_add)}, removed={len(to_remove)}, "
        f"repo_changed={repo_changed}, dist_changed={dist_changed})",
        flush=True,
    )


def reconcile_file_repo(client: PulpClient, spec: dict, *, content_guard: str | None = None) -> None:
    """Reconcile a curated FileRepository with exact SHA-256-pinned entries and FileDistribution."""

    def _build_units(current_by_key: dict[tuple[str, str], str]) -> dict[tuple[str, str], str]:
        desired: dict[tuple[str, str], str] = {}
        for entry in spec.get("files") or []:
            key = (str(entry["relative_path"]), str(entry["sha256"]))
            desired[key] = current_by_key.get(key) or ensure_file_content(
                client, entry["relative_path"], entry["url"], entry["sha256"]
            )
        return desired

    _sync_file_units(
        client,
        spec["name"],
        spec["base_path"],
        spec["retain_repo_versions"],
        _build_units,
        content_guard=content_guard,
    )


def reconcile_cargo_repo(
    client: PulpClient,
    cfg: Config,
    spec: dict,
    *,
    content_guard: str | None = None,
) -> None:
    """Reconcile a lockfile-driven sparse Cargo FileRepository with publish-age cool-off."""
    auth_header = _load_extra_auth_header(cfg)
    auth_origin = _url_origin(cfg.extra_repos_url) if cfg.extra_repos_url else None
    cooloff_days = int(spec.get("cooloff_days", DEFAULT_COOLOFF_DAYS))
    base_path = str(spec["base_path"]).strip("/")
    content_origin = str(spec.get("content_origin") or DEFAULT_CARGO_CONTENT_ORIGIN).rstrip("/")

    versions_by_name: dict[str, dict[str, str]] = {}
    for lf_entry in spec.get("lockfiles") or []:
        lf_url = str(lf_entry["url"] if isinstance(lf_entry, dict) else lf_entry).strip()
        if not lf_url:
            continue
        lock_text = fetch_url_bytes(lf_url, auth_header=auth_header, auth_origin=auth_origin).decode("utf-8")
        for name, version, checksum in parse_cargo_lock(lock_text):
            versions_map = versions_by_name.setdefault(name, {})
            if version in versions_map and versions_map[version] != checksum:
                raise RuntimeError(f"Conflicting checksum for {name} {version}")
            versions_map[version] = checksum

    def _build_units(current_by_key: dict[tuple[str, str], str]) -> dict[tuple[str, str], str]:
        desired: dict[tuple[str, str], str] = {}
        config_doc: dict[str, object] = {
            "dl": f"{content_origin}/{base_path}/crates/{{crate}}/{{crate}}-{{version}}.crate",
        }
        if content_guard is not None:
            config_doc["auth-required"] = True
        config_bytes = (json.dumps(config_doc, separators=(",", ":")) + "\n").encode("utf-8")
        cfg_key = ("config.json", hashlib.sha256(config_bytes).hexdigest())
        desired[cfg_key] = current_by_key.get(cfg_key) or ensure_inline_file_content(
            client, "config.json", config_bytes
        )

        for name in sorted(versions_by_name):
            versions = versions_by_name[name]
            for version, checksum in sorted(versions.items()):
                crate_rel = f"crates/{name}/{name}-{version}.crate"
                crate_key = (crate_rel, checksum)
                if crate_key in current_by_key:
                    desired[crate_key] = current_by_key[crate_key]
                else:
                    enforce_crate_cooloff(name, version, cooloff_days)
                    crate_url = (
                        f"{DEFAULT_CRATES_DOWNLOAD_BASE}/"
                        f"{urllib.parse.quote(name, safe='')}/"
                        f"{urllib.parse.quote(name, safe='')}-{urllib.parse.quote(version, safe='')}.crate"
                    )
                    desired[crate_key] = ensure_file_content(client, crate_rel, crate_url, checksum)

            index_rel = sparse_index_relpath(name)
            index_bytes = build_filtered_sparse_index(name, set(versions))
            index_key = (index_rel, hashlib.sha256(index_bytes).hexdigest())
            desired[index_key] = current_by_key.get(index_key) or ensure_inline_file_content(
                client, index_rel, index_bytes
            )

        return desired

    _sync_file_units(
        client,
        spec["name"],
        base_path,
        spec["retain_repo_versions"],
        _build_units,
        content_guard=content_guard,
    )


def fetch_extra_catalog(cfg: Config) -> dict:
    """Fetch optional JSON repo overlay from private Forgejo artifacts repository."""
    if not cfg.extra_repos_url:
        return {}
    if not cfg.extra_repos_username_path or not cfg.extra_repos_password_path:
        return {}
    if not Path(cfg.extra_repos_username_path).exists() or not Path(cfg.extra_repos_password_path).exists():
        print("Skipping extra repos overlay: credentials not mounted yet", flush=True)
        return {}
    username = read_secret(cfg.extra_repos_username_path)
    password = read_secret(cfg.extra_repos_password_path)
    creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        cfg.extra_repos_url,
        headers={"Authorization": f"Basic {creds}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print("No extra repos overlay found at EXTRA_REPOS_URL (404); skipping", flush=True)
            return {}
        raise


def merge_catalogs(base_catalog: dict, extra_catalog: dict) -> dict:
    """Merge base and overlay deb_repos, file_repos, and cargo_repos by repository name."""
    deb_by_name: dict[str, dict] = {
        str(repo["name"]): dict(repo) for repo in (base_catalog.get("deb_repos") or [])
    }
    for repo in extra_catalog.get("deb_repos") or []:
        deb_by_name[str(repo["name"])] = dict(repo)

    file_by_name: dict[str, dict] = {}
    for repo in list(base_catalog.get("file_repos") or []) + list(extra_catalog.get("file_repos") or []):
        name = str(repo["name"])
        if name not in file_by_name:
            merged = dict(repo)
            merged["files"] = list(repo.get("files") or [])
            file_by_name[name] = merged
            continue
        existing = file_by_name[name]
        seen = {(str(f["relative_path"]), str(f["sha256"])) for f in existing.get("files") or []}
        for f in repo.get("files") or []:
            key = (str(f["relative_path"]), str(f["sha256"]))
            if key not in seen:
                seen.add(key)
                existing["files"].append(dict(f))

    cargo_by_name: dict[str, dict] = {}
    for repo in list(base_catalog.get("cargo_repos") or []) + list(extra_catalog.get("cargo_repos") or []):
        name = str(repo["name"])
        if name not in cargo_by_name:
            merged = dict(repo)
            merged["lockfiles"] = list(repo.get("lockfiles") or [])
            cargo_by_name[name] = merged
            continue
        existing = cargo_by_name[name]
        seen_urls = {
            str(entry["url"] if isinstance(entry, dict) else entry).strip()
            for entry in existing.get("lockfiles") or []
        }
        for entry in repo.get("lockfiles") or []:
            url = str(entry["url"] if isinstance(entry, dict) else entry).strip()
            if url and url not in seen_urls:
                seen_urls.add(url)
                existing["lockfiles"].append(entry)

    return {
        "deb_repos": list(deb_by_name.values()),
        "file_repos": list(file_by_name.values()),
        "cargo_repos": list(cargo_by_name.values()),
    }


def main() -> int:
    """Run declarative Pulp repository and curated file reconciliation."""
    cfg = load_config()
    base_catalog = json.loads(cfg.repos_config_path.read_text(encoding="utf-8"))
    extra_catalog = fetch_extra_catalog(cfg)
    catalog = merge_catalogs(base_catalog, extra_catalog)
    client = PulpClient(cfg.api_base, cfg.admin_username, cfg.admin_password, cfg.task_timeout_seconds)
    wait_for_ready(client, cfg)

    guard_href = ensure_content_guard(client, cfg.content_guard_reader_user) if cfg.enable_content_guard else None

    if cfg.sync_mode in ("all", "files"):
        for file_repo in catalog.get("file_repos") or []:
            reconcile_file_repo(client, file_repo, content_guard=guard_href)

    if cfg.sync_mode in ("all", "files", "cargo"):
        for cargo_repo in catalog.get("cargo_repos") or []:
            reconcile_cargo_repo(client, cfg, cargo_repo, content_guard=guard_href)

    if cfg.sync_mode in ("all", "deb"):
        for deb_repo in catalog.get("deb_repos") or []:
            reconcile_deb_repo(
                client,
                deb_repo,
                skip_existing_sync=cfg.skip_existing_deb_sync,
                content_guard=guard_href,
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
