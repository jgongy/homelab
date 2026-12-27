#!/usr/bin/env python3
"""Stage the Flux-sliced local app Helm chart from source-watcher for Harbor OCI push."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from container environment variables."""

    harbor_api_base: str
    admin_password: str
    project_name: str
    chart_name: str
    chart_version: str
    kube_api_base: str
    artifact_namespace: str
    artifact_name: str
    sa_token_path: Path
    sa_ca_path: Path
    output_dir: Path
    ready_attempts: int
    ready_interval_seconds: int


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


def load_config() -> Config:
    """Load runtime configuration from container environment variables."""
    return Config(
        harbor_api_base=require_env("HARBOR_API_BASE").rstrip("/"),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        project_name=require_env("PROJECT_NAME"),
        chart_name=require_env("CHART_NAME"),
        chart_version=require_env("CHART_VERSION"),
        kube_api_base=require_env("KUBE_API_BASE").rstrip("/"),
        artifact_namespace=require_env("ARTIFACT_NAMESPACE"),
        artifact_name=require_env("ARTIFACT_NAME"),
        sa_token_path=Path(require_env("SA_TOKEN_PATH")),
        sa_ca_path=Path(require_env("SA_CA_PATH")),
        output_dir=Path(require_env("OUTPUT_DIR")),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


def http_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    ssl_context: ssl.SSLContext | None = None,
    allow_404: bool = False,
) -> tuple[int, dict | list | None]:
    """Send an HTTP GET request and return (status_code, decoded_json)."""
    req = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})}, method="GET")
    try:
        with urllib.request.urlopen(req, context=ssl_context, timeout=30) as resp:
            raw = resp.read().decode("utf-8").strip()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        if allow_404 and exc.code == 404:
            return 404, None
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GET {url} failed ({exc.code}): {body}") from exc


def wait_for_harbor_project(cfg: Config, auth_headers: dict[str, str]) -> None:
    """Wait until Harbor is healthy and the destination project exists."""
    last_error = "no response"
    query = urllib.parse.urlencode({"name": cfg.project_name, "page": "1", "page_size": "50"})
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            _, health = http_json(f"{cfg.harbor_api_base}/api/v2.0/health")
            if not (isinstance(health, dict) and health.get("status") == "healthy"):
                last_error = f"health={health}"
            else:
                _, projects = http_json(
                    f"{cfg.harbor_api_base}/api/v2.0/projects?{query}",
                    headers=auth_headers,
                )
                if isinstance(projects, list) and any(
                    isinstance(p, dict) and p.get("name") == cfg.project_name for p in projects
                ):
                    print(f"Harbor and project {cfg.project_name} ready on attempt {attempt}", flush=True)
                    return
                last_error = f"project {cfg.project_name} not created yet"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Harbor project {cfg.project_name} did not become ready: {last_error}")


def artifact_exists(cfg: Config, auth_headers: dict[str, str]) -> bool:
    """Return True if Harbor already holds the target chart version."""
    repo = urllib.parse.quote(cfg.chart_name, safe="")
    tag = urllib.parse.quote(cfg.chart_version, safe="")
    url = f"{cfg.harbor_api_base}/api/v2.0/projects/{cfg.project_name}/repositories/{repo}/artifacts/{tag}"
    status, _ = http_json(url, headers=auth_headers, allow_404=True)
    return status == 200


def fetch_external_artifact_url(cfg: Config) -> str:
    """Poll Flux ExternalArtifact status until the tarball URL is ready."""
    kube_ctx = ssl.create_default_context(cafile=str(cfg.sa_ca_path))
    kube_headers = {"Authorization": f"Bearer {cfg.sa_token_path.read_text(encoding='utf-8').strip()}"}
    ea_url = (
        f"{cfg.kube_api_base}/apis/source.extensions.fluxcd.io/v1beta1/namespaces/"
        f"{cfg.artifact_namespace}/externalartifacts/{cfg.artifact_name}"
    )

    last_status = "not fetched"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            _, obj = http_json(ea_url, headers=kube_headers, ssl_context=kube_ctx)
            artifact = ((obj or {}).get("status") or {}).get("artifact") or {}
            url = str(artifact.get("url") or "")
            if url:
                print(
                    f"Found ExternalArtifact {cfg.artifact_name} revision={artifact.get('revision')} on attempt {attempt}",
                    flush=True,
                )
                return url
            last_status = "status.artifact.url empty"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_status = str(exc)
        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Timed out waiting for ExternalArtifact {cfg.artifact_name}: {last_status}")


def download_and_extract(url: str, output_dir: Path, chart_name: str, chart_version: str) -> None:
    """Download ExternalArtifact tarball, extract safely, and verify Chart.yaml version."""
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output_dir.parent, prefix="artifact-", suffix=".tgz", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, tmp_path.open("wb") as out:
            shutil.copyfileobj(resp, out)

        dest_resolved = output_dir.resolve()
        with tarfile.open(tmp_path, "r:*") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise RuntimeError(f"Refusing symlink/hardlink in chart artifact: {member.name}")
                clean = member.name
                while clean.startswith("./"):
                    clean = clean[2:]
                clean = clean.lstrip("/")
                if not clean or clean == ".":
                    continue
                if clean.startswith("/") or ".." in Path(clean).parts:
                    raise RuntimeError(f"Unsafe path in chart artifact: {member.name}")
                target = (dest_resolved / clean).resolve()
                if not target.is_relative_to(dest_resolved):
                    raise RuntimeError(f"Escaping path in chart artifact: {member.name}")
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src is None:
                        raise RuntimeError(f"Failed to read tar member: {member.name}")
                    with src, target.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
    finally:
        tmp_path.unlink(missing_ok=True)

    chart_dir = output_dir / chart_name
    chart_yaml = chart_dir / "Chart.yaml"
    if not chart_yaml.is_file():
        raise RuntimeError(f"Expected Chart.yaml missing at {chart_yaml}")

    raw_chart = chart_yaml.read_text(encoding="utf-8")
    ver_match = re.search(r"^version:\s*[\"']?([^\s\"'#]+)[\"']?", raw_chart, re.MULTILINE)
    if not ver_match:
        raise RuntimeError(f"Could not parse version from {chart_yaml}")
    found_ver = ver_match.group(1)
    if found_ver != chart_version:
        raise RuntimeError(
            f"Chart.yaml version {found_ver!r} does not match configured CHART_VERSION {chart_version!r}"
        )
    print(f"Staged chart {chart_name} version {found_ver} at {chart_dir}", flush=True)


def main() -> int:
    """Check Harbor for the local chart version and stage from source-watcher if missing."""
    cfg = load_config()
    chart_dir = cfg.output_dir / cfg.chart_name
    if chart_dir.exists():
        shutil.rmtree(chart_dir)

    creds = base64.b64encode(f"admin:{cfg.admin_password}".encode("utf-8")).decode("ascii")
    auth_headers = {"Authorization": f"Basic {creds}"}

    wait_for_harbor_project(cfg, auth_headers)
    if artifact_exists(cfg, auth_headers):
        print(f"Harbor already has {cfg.project_name}/{cfg.chart_name}:{cfg.chart_version}", flush=True)
        return 0

    artifact_url = fetch_external_artifact_url(cfg)
    download_and_extract(artifact_url, cfg.output_dir, cfg.chart_name, cfg.chart_version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
