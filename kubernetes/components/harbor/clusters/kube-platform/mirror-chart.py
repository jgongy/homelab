#!/usr/bin/env python3
"""Stage a Flux-fetched Helm chart tarball for OCI push into Harbor when missing."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from environment variables."""

    harbor_api_base: str
    admin_password: str
    project_name: str
    chart_name: str
    chart_version: str
    kube_api_base: str
    helmchart_namespace: str
    helmchart_name: str
    sa_token_path: Path
    sa_ca_path: Path
    output_path: Path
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
        helmchart_namespace=require_env("HELMCHART_NAMESPACE"),
        helmchart_name=require_env("HELMCHART_NAME"),
        sa_token_path=Path(require_env("SA_TOKEN_PATH")),
        sa_ca_path=Path(require_env("SA_CA_PATH")),
        output_path=Path(require_env("OUTPUT_PATH")),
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


def fetch_chart_artifact_url(cfg: Config) -> str:
    """Poll Flux HelmChart status until the target version tarball URL is ready."""
    kube_ctx = ssl.create_default_context(cafile=str(cfg.sa_ca_path))
    kube_headers = {"Authorization": f"Bearer {cfg.sa_token_path.read_text(encoding='utf-8').strip()}"}
    hc_url = (
        f"{cfg.kube_api_base}/apis/source.toolkit.fluxcd.io/v1/namespaces/"
        f"{cfg.helmchart_namespace}/helmcharts/{cfg.helmchart_name}"
    )

    last_status = "not fetched"
    for attempt in range(1, cfg.ready_attempts + 1):
        _, obj = http_json(hc_url, headers=kube_headers, ssl_context=kube_ctx)
        artifact = ((obj or {}).get("status") or {}).get("artifact") or {}
        revision = str(artifact.get("revision") or "")
        url = str(artifact.get("url") or "")
        if url and (revision == cfg.chart_version or revision == cfg.chart_version.lstrip("v")):
            print(f"Found Flux HelmChart {cfg.helmchart_name} revision={revision} on attempt {attempt}", flush=True)
            return url
        last_status = f"revision={revision!r} url={url!r}"
        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Timed out waiting for HelmChart {cfg.helmchart_name} {cfg.chart_version}: {last_status}")


def download_chart(url: str, output_path: Path) -> None:
    """Download chart tarball atomically to the shared workspace path."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".tmp")
    with urllib.request.urlopen(url, timeout=60) as resp, tmp_path.open("wb") as out:
        shutil.copyfileobj(resp, out)
    tmp_path.replace(output_path)
    print(f"Staged chart tarball at {output_path} ({output_path.stat().st_size} bytes)", flush=True)


def main() -> int:
    """Check Harbor for the chart version and stage tarball from source-controller if missing."""
    cfg = load_config()
    if cfg.output_path.exists():
        cfg.output_path.unlink()

    creds = base64.b64encode(f"admin:{cfg.admin_password}".encode("utf-8")).decode("ascii")
    auth_headers = {"Authorization": f"Basic {creds}"}

    wait_for_harbor_project(cfg, auth_headers)
    if artifact_exists(cfg, auth_headers):
        print(f"Harbor already has {cfg.project_name}/{cfg.chart_name}:{cfg.chart_version}", flush=True)
        return 0

    artifact_url = fetch_chart_artifact_url(cfg)
    download_chart(artifact_url, cfg.output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
