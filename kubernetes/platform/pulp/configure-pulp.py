#!/usr/bin/env python3
"""Declaratively reconcile Pulp 3 APT mirrors and SHA-256-pinned curated file repositories."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

CHUNK_SIZE = 65536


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
    if sync_mode not in ("all", "files", "deb"):
        raise RuntimeError(f"Invalid SYNC_MODE {sync_mode!r}: expected all, files, or deb")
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


def reconcile_deb_repo(client: PulpClient, spec: dict, *, skip_existing_sync: bool = False) -> None:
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


def reconcile_file_repo(client: PulpClient, spec: dict) -> None:
    """Reconcile a curated FileRepository with exact SHA-256-pinned entries and FileDistribution."""
    name = spec["name"]
    repo_payload = {
        "name": name,
        "retain_repo_versions": spec["retain_repo_versions"],
        "autopublish": True,
        "manifest": "PULP_MANIFEST",
    }
    repo_obj, repo_changed = client.ensure_resource("/pulp/api/v3/repositories/file/file/", name, repo_payload)
    repo_href = str(repo_obj["pulp_href"])
    latest_version_href = str(repo_obj["latest_version_href"])

    ver_q = urllib.parse.quote(latest_version_href, safe="")
    current_units = client.list_paginated(f"/pulp/api/v3/content/file/files/?repository_version={ver_q}&limit=100")
    current_by_key = {
        (str(unit["relative_path"]), str(unit.get("sha256") or unit.get("digest"))): str(unit["pulp_href"])
        for unit in current_units
    }

    desired_files = spec.get("files") or []
    desired_by_key = {(entry["relative_path"], entry["sha256"]): entry for entry in desired_files}

    to_add: list[str] = []
    for key, entry in desired_by_key.items():
        if key not in current_by_key:
            to_add.append(ensure_file_content(client, entry["relative_path"], entry["url"], entry["sha256"]))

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
        "base_path": spec["base_path"],
        "repository": repo_href,
    }
    _, dist_changed = client.ensure_resource("/pulp/api/v3/distributions/file/file/", name, dist_payload)
    print(
        f"Reconciled file repo {name} (added={len(to_add)}, removed={len(to_remove)}, "
        f"repo_changed={repo_changed}, dist_changed={dist_changed})",
        flush=True,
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
    """Merge base and overlay deb_repos and file_repos declaratively by repository name."""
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

    return {
        "deb_repos": list(deb_by_name.values()),
        "file_repos": list(file_by_name.values()),
    }


def main() -> int:
    """Run declarative Pulp repository and curated file reconciliation."""
    cfg = load_config()
    base_catalog = json.loads(cfg.repos_config_path.read_text(encoding="utf-8"))
    extra_catalog = fetch_extra_catalog(cfg)
    catalog = merge_catalogs(base_catalog, extra_catalog)
    client = PulpClient(cfg.api_base, cfg.admin_username, cfg.admin_password, cfg.task_timeout_seconds)
    wait_for_ready(client, cfg)

    if cfg.sync_mode in ("all", "files"):
        for file_repo in catalog.get("file_repos") or []:
            reconcile_file_repo(client, file_repo)

    if cfg.sync_mode in ("all", "deb"):
        for deb_repo in catalog.get("deb_repos") or []:
            reconcile_deb_repo(client, deb_repo, skip_existing_sync=cfg.skip_existing_deb_sync)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
