#!/usr/bin/env python3
"""Bootstrap Harbor OIDC auth, upstream registries, and proxy cache projects idempotently."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class UpstreamSpec:
    """Upstream container registry definition for a Harbor proxy cache project."""

    registry_name: str
    registry_type: str
    url: str
    project_name: str


@dataclass(frozen=True)
class ProjectSpec:
    """Desired Harbor project configuration (local or pull-through proxy cache)."""

    name: str
    public: str
    auto_scan: str
    registry_name: str | None = None
    retention_days: int | None = None


UPSTREAMS = (
    UpstreamSpec("dockerhub", "docker-hub", "https://hub.docker.com", "proxy-dockerhub"),
    UpstreamSpec("ghcr", "github-ghcr", "https://ghcr.io", "proxy-ghcr"),
    UpstreamSpec("quay", "docker-registry", "https://quay.io", "proxy-quay"),
    UpstreamSpec("registry-k8s", "docker-registry", "https://registry.k8s.io", "proxy-registry-k8s"),
    UpstreamSpec("gcr", "docker-registry", "https://gcr.io", "proxy-gcr"),
    UpstreamSpec("mcr", "docker-registry", "https://mcr.microsoft.com", "proxy-mcr"),
    UpstreamSpec("factory-talos", "docker-registry", "https://factory.talos.dev", "proxy-factory-talos"),
    UpstreamSpec("us-docker-pkg-dev", "docker-registry", "https://us-docker.pkg.dev", "proxy-us-docker-pkg-dev"),
)

LOCAL_PROJECTS = (
    ProjectSpec(name="gitops", public="true", auto_scan="false"),
    ProjectSpec(name="charts", public="true", auto_scan="false"),
    # Keep artifacts private so internal pulls require auth. Push replication to kube-dmz
    # zot is configured in ./zot-replication/ to avoid a cyclic bootstrap dependency with DMZ workers.
    ProjectSpec(name="artifacts", public="false", auto_scan="true"),
)

DMZ_PULL_ROBOT_NAME = "kube-dmz-pull"
DMZ_PULL_PROJECTS = (
    "proxy-dockerhub",
    "proxy-ghcr",
    "proxy-quay",
    "proxy-registry-k8s",
    "proxy-us-docker-pkg-dev",
)
ARTIFACTS_CI_ROBOT_NAME = "artifacts-ci"
ARTIFACTS_PULL_ROBOT_NAME = "artifacts-pull"


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from ConfigMap env vars and mounted Secret files."""

    api_base: str
    admin_password: str
    dmz_pull_secret: str
    artifacts_ci_secret: str
    artifacts_pull_secret: str
    oidc_endpoint: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_admin_group: str
    retention_days: int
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
    """Load runtime configuration from ConfigMap and Secret mounts."""
    return Config(
        api_base=require_env("HARBOR_API_BASE").rstrip("/"),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        dmz_pull_secret=read_secret(require_env("DMZ_PULL_SECRET_PATH")),
        artifacts_ci_secret=read_secret(require_env("ARTIFACTS_CI_SECRET_PATH")),
        artifacts_pull_secret=read_secret(require_env("ARTIFACTS_PULL_SECRET_PATH")),
        oidc_endpoint=require_env("OIDC_ENDPOINT"),
        oidc_client_id=read_secret(require_env("OIDC_CLIENT_ID_PATH")),
        oidc_client_secret=read_secret(require_env("OIDC_CLIENT_SECRET_PATH")),
        oidc_admin_group=require_env("OIDC_ADMIN_GROUP"),
        retention_days=int(require_env("PROXY_RETENTION_DAYS")),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


class HarborClient:
    """Minimal stdlib HTTP JSON client for Harbor API v2.0."""

    def __init__(self, base_url: str, admin_password: str) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"admin:{admin_password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"

    def request(self, method: str, path: str, payload: dict | None = None, *, auth: bool = True) -> dict | list | None:
        """Send an HTTP JSON request to Harbor and return decoded JSON if present."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"Accept": "application/json"}
        if auth:
            headers["Authorization"] = self.auth_header
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Harbor {method} {path} failed ({exc.code}): {body}") from exc


def wait_for_ready(client: HarborClient, cfg: Config) -> None:
    """Wait until Harbor /api/v2.0/health reports all components healthy."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            health = client.request("GET", "/api/v2.0/health", auth=False)
            if isinstance(health, dict) and health.get("status") == "healthy":
                print(f"Harbor healthy on attempt {attempt}", flush=True)
                return
            last_error = f"health={health}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Harbor did not become healthy after {cfg.ready_attempts} attempts: {last_error}")


def reconcile_oidc(client: HarborClient, cfg: Config) -> None:
    """Configure Harbor OIDC authentication against kube-platform Authentik."""
    desired = {
        "auth_mode": "oidc_auth",
        "oidc_name": "Authentik",
        "oidc_endpoint": cfg.oidc_endpoint,
        "oidc_client_id": cfg.oidc_client_id,
        "oidc_client_secret": cfg.oidc_client_secret,
        "oidc_scope": "openid,profile,email,groups",
        "oidc_groups_claim": "groups",
        "oidc_admin_group": cfg.oidc_admin_group,
        "oidc_user_claim": "preferred_username",
        "oidc_auto_onboard": True,
        "oidc_verify_cert": True,
    }
    # Always send PUT so oidc_client_secret rotations/updates propagate (GET redacts secrets).
    client.request("PUT", "/api/v2.0/configurations", desired)
    print("Configured Harbor OIDC authentication via Authentik", flush=True)


def list_registries(client: HarborClient) -> dict[str, dict]:
    """Return all configured Harbor registry endpoints keyed by name."""
    items = client.request("GET", "/api/v2.0/registries?page=1&page_size=100") or []
    return {r["name"]: r for r in items if isinstance(r, dict) and r.get("name")}


def ensure_registries(client: HarborClient) -> dict[str, int]:
    """Idempotently create upstream registry endpoints and return name -> id map."""
    existing = list_registries(client)
    created_any = False
    for spec in UPSTREAMS:
        current = existing.get(spec.registry_name)
        if current is not None:
            if current.get("type") != spec.registry_type:
                client.request("DELETE", f"/api/v2.0/registries/{current['id']}")
                print(
                    f"Deleted upstream registry {spec.registry_name} (type {current.get('type')} -> {spec.registry_type})",
                    flush=True,
                )
            else:
                if current.get("url") != spec.url or current.get("insecure"):
                    client.request(
                        "PUT",
                        f"/api/v2.0/registries/{current['id']}",
                        {"name": spec.registry_name, "type": spec.registry_type, "url": spec.url, "insecure": False},
                    )
                    print(f"Updated upstream registry {spec.registry_name}", flush=True)
                continue

        client.request(
            "POST",
            "/api/v2.0/registries",
            {"name": spec.registry_name, "type": spec.registry_type, "url": spec.url, "insecure": False},
        )
        print(f"Created upstream registry {spec.registry_name} ({spec.url})", flush=True)
        created_any = True

    if created_any:
        existing = list_registries(client)

    return {name: int(reg["id"]) for name, reg in existing.items()}


def ensure_projects(client: HarborClient, specs: tuple[ProjectSpec, ...], registry_ids: dict[str, int]) -> None:
    """Idempotently ensure each Harbor project exists with the desired metadata."""
    for spec in specs:
        query = urllib.parse.urlencode({"name": spec.name, "page": "1", "page_size": "100"})
        found = client.request("GET", f"/api/v2.0/projects?{query}") or []
        match = next((p for p in found if isinstance(p, dict) and p.get("name") == spec.name), None)

        if match is None:
            payload: dict[str, object] = {
                "project_name": spec.name,
                "metadata": {"public": spec.public, "auto_scan": spec.auto_scan},
            }
            if spec.registry_name is not None:
                payload["registry_id"] = registry_ids[spec.registry_name]
            if spec.retention_days is not None:
                payload["retention_days"] = spec.retention_days
            client.request("POST", "/api/v2.0/projects", payload)
            print(f"Created project {spec.name}", flush=True)
            continue

        meta = match.get("metadata") or {}
        if meta.get("public") != spec.public or meta.get("auto_scan") != spec.auto_scan:
            updated_meta = dict(meta)
            updated_meta["public"] = spec.public
            updated_meta["auto_scan"] = spec.auto_scan
            client.request(
                "PUT",
                f"/api/v2.0/projects/{match['project_id']}",
                {"metadata": updated_meta},
            )
            print(f"Updated project metadata on {spec.name}", flush=True)
        else:
            print(f"Project {spec.name} already configured", flush=True)


def _normalize_robot_permissions(perms: list | None) -> tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...]:
    """Normalize Harbor robot permission blocks for idempotent equality checks."""
    normalized: list[tuple[str, str, tuple[tuple[str, str], ...]]] = []
    for entry in perms or []:
        if not isinstance(entry, dict):
            continue
        access = tuple(
            sorted(
                (str(a.get("resource", "")), str(a.get("action", "")))
                for a in (entry.get("access") or [])
                if isinstance(a, dict)
            )
        )
        normalized.append((str(entry.get("kind", "")), str(entry.get("namespace", "")), access))
    return tuple(sorted(normalized))


def ensure_system_robot(
    client: HarborClient,
    *,
    short_name: str,
    description: str,
    permissions: list[dict],
    secret: str,
) -> None:
    """Idempotently ensure a Harbor system robot exists with desired permissions and synced secret."""
    full_name = f"robot${short_name}"
    robots = client.request("GET", "/api/v2.0/robots?page=1&page_size=100") or []
    existing = next(
        (
            r
            for r in robots
            if isinstance(r, dict) and r.get("name") in (full_name, short_name)
        ),
        None,
    )

    if existing is None:
        created = client.request(
            "POST",
            "/api/v2.0/robots",
            {
                "name": short_name,
                "description": description,
                "duration": -1,
                "level": "system",
                "disable": False,
                "permissions": permissions,
            },
        )
        if not isinstance(created, dict) or "id" not in created:
            raise RuntimeError(f"Unexpected Harbor robot creation response for {full_name}")
        robot_id = int(created["id"])
        print(f"Created Harbor robot {full_name} (id={robot_id})", flush=True)
    else:
        robot_id = int(existing["id"])
        robot_name = str(existing.get("name") or full_name)
        perms_match = _normalize_robot_permissions(existing.get("permissions")) == _normalize_robot_permissions(
            permissions
        )
        if (
            not perms_match
            or (existing.get("description") or "") != description
            or existing.get("disable") is not False
            or existing.get("duration") != -1
        ):
            client.request(
                "PUT",
                f"/api/v2.0/robots/{robot_id}",
                {
                    "id": robot_id,
                    "name": robot_name,
                    "description": description,
                    "duration": -1,
                    "level": "system",
                    "disable": False,
                    "permissions": permissions,
                },
            )
            print(f"Updated Harbor robot permissions for {robot_name}", flush=True)
        else:
            print(f"Harbor robot {robot_name} permissions already up to date", flush=True)

    client.request("PATCH", f"/api/v2.0/robots/{robot_id}", {"secret": secret})
    print(f"Synchronized secret for Harbor robot {full_name}", flush=True)


def reconcile_robots(client: HarborClient, cfg: Config) -> None:
    """Reconcile least-privilege Harbor system robots for DMZ pulls and artifacts project access."""
    ensure_system_robot(
        client,
        short_name=DMZ_PULL_ROBOT_NAME,
        description="Pull-only robot for kube-dmz",
        permissions=[
            {
                "kind": "project",
                "namespace": project,
                "access": [{"resource": "repository", "action": "pull"}],
            }
            for project in DMZ_PULL_PROJECTS
        ],
        secret=cfg.dmz_pull_secret,
    )
    ensure_system_robot(
        client,
        short_name=ARTIFACTS_CI_ROBOT_NAME,
        description="Pull/push CI robot for artifacts project",
        permissions=[
            {
                "kind": "project",
                "namespace": "artifacts",
                "access": [
                    {"resource": "repository", "action": "pull"},
                    {"resource": "repository", "action": "push"},
                ],
            }
        ],
        secret=cfg.artifacts_ci_secret,
    )
    ensure_system_robot(
        client,
        short_name=ARTIFACTS_PULL_ROBOT_NAME,
        description="Pull-only robot for artifacts project",
        permissions=[
            {
                "kind": "project",
                "namespace": "artifacts",
                "access": [{"resource": "repository", "action": "pull"}],
            }
        ],
        secret=cfg.artifacts_pull_secret,
    )


def main() -> int:
    """Reconcile Harbor OIDC, upstream registries, and projects."""
    cfg = load_config()
    client = HarborClient(cfg.api_base, cfg.admin_password)
    wait_for_ready(client, cfg)
    reconcile_oidc(client, cfg)
    registry_ids = ensure_registries(client)
    proxy_specs = tuple(
        ProjectSpec(
            name=u.project_name,
            public="true",
            auto_scan="true",
            registry_name=u.registry_name,
            retention_days=cfg.retention_days,
        )
        for u in UPSTREAMS
    )
    ensure_projects(client, (*proxy_specs, *LOCAL_PROJECTS), registry_ids)
    reconcile_robots(client, cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
