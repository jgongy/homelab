#!/usr/bin/env python3
"""Bootstrap Forgejo primary repos, push mirrors to GitHub, CI bot, and webhooks."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from ConfigMap env vars and mounted Secret files."""

    api_base: str
    admin_username: str
    admin_password: str
    org_name: str
    homelab_repo_name: str
    homelab_seed_clone_addr: str
    homelab_push_mirror_url: str
    homelab_push_mirror_username: str
    homelab_push_mirror_token: str
    homelab_push_mirror_interval: str
    artifacts_repo_name: str
    artifacts_seed_clone_addr: str
    artifacts_push_mirror_url: str
    artifacts_push_mirror_username: str
    artifacts_push_mirror_token: str
    artifacts_push_mirror_interval: str
    ci_username: str
    ci_password: str
    ci_email: str
    rightsizing_bot_username: str
    rightsizing_bot_password: str
    rightsizing_bot_email: str
    flux_reader_username: str
    flux_reader_password: str
    flux_reader_email: str
    argocd_reader_username: str
    argocd_reader_password: str
    argocd_reader_email: str
    homelab_protected_branch: str
    homelab_push_whitelist_teams: tuple[str, ...]
    artifacts_webhook_url: str
    artifacts_webhook_secret: str
    flux_receiver_name: str
    flux_receiver_namespace: str
    flux_platform_webhook_base: str
    flux_platform_webhook_secret: str
    flux_internal_webhook_base: str
    flux_internal_webhook_secret: str
    argocd_webhook_url: str
    argocd_webhook_secret: str
    rightsizing_webhook_url: str
    rightsizing_webhook_secret: str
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
        api_base=require_env("FORGEJO_API_BASE").rstrip("/"),
        admin_username=read_secret(require_env("ADMIN_USERNAME_PATH")),
        admin_password=read_secret(require_env("ADMIN_PASSWORD_PATH")),
        org_name=require_env("ORG_NAME"),
        homelab_repo_name=require_env("HOMELAB_REPO_NAME"),
        homelab_seed_clone_addr=require_env("HOMELAB_SEED_CLONE_ADDR"),
        homelab_push_mirror_url=require_env("HOMELAB_PUSH_MIRROR_URL"),
        homelab_push_mirror_username=require_env("HOMELAB_PUSH_MIRROR_USERNAME"),
        homelab_push_mirror_token=read_secret(require_env("HOMELAB_PUSH_MIRROR_TOKEN_PATH")),
        homelab_push_mirror_interval=require_env("HOMELAB_PUSH_MIRROR_INTERVAL"),
        artifacts_repo_name=require_env("ARTIFACTS_REPO_NAME"),
        artifacts_seed_clone_addr=require_env("ARTIFACTS_SEED_CLONE_ADDR"),
        artifacts_push_mirror_url=require_env("ARTIFACTS_PUSH_MIRROR_URL"),
        artifacts_push_mirror_username=require_env("ARTIFACTS_PUSH_MIRROR_USERNAME"),
        artifacts_push_mirror_token=read_secret(require_env("ARTIFACTS_PUSH_MIRROR_TOKEN_PATH")),
        artifacts_push_mirror_interval=require_env("ARTIFACTS_PUSH_MIRROR_INTERVAL"),
        ci_username=read_secret(require_env("CI_USERNAME_PATH")),
        ci_password=read_secret(require_env("CI_PASSWORD_PATH")),
        ci_email=require_env("CI_EMAIL"),
        rightsizing_bot_username=read_secret(require_env("RIGHTSIZING_BOT_USERNAME_PATH")),
        rightsizing_bot_password=read_secret(require_env("RIGHTSIZING_BOT_PASSWORD_PATH")),
        rightsizing_bot_email=require_env("RIGHTSIZING_BOT_EMAIL"),
        flux_reader_username=read_secret(require_env("FLUX_READER_USERNAME_PATH")),
        flux_reader_password=read_secret(require_env("FLUX_READER_PASSWORD_PATH")),
        flux_reader_email=require_env("FLUX_READER_EMAIL"),
        argocd_reader_username=read_secret(require_env("ARGOCD_READER_USERNAME_PATH")),
        argocd_reader_password=read_secret(require_env("ARGOCD_READER_PASSWORD_PATH")),
        argocd_reader_email=require_env("ARGOCD_READER_EMAIL"),
        homelab_protected_branch=require_env("HOMELAB_PROTECTED_BRANCH"),
        homelab_push_whitelist_teams=tuple(
            part.strip() for part in require_env("HOMELAB_PUSH_WHITELIST_TEAMS").split(",") if part.strip()
        ),
        artifacts_webhook_url=require_env("ARTIFACTS_WEBHOOK_URL"),
        artifacts_webhook_secret=read_secret(require_env("ARTIFACTS_WEBHOOK_SECRET_PATH")),
        flux_receiver_name=require_env("FLUX_RECEIVER_NAME"),
        flux_receiver_namespace=require_env("FLUX_RECEIVER_NAMESPACE"),
        flux_platform_webhook_base=require_env("FLUX_PLATFORM_WEBHOOK_BASE"),
        flux_platform_webhook_secret=read_secret(require_env("FLUX_PLATFORM_WEBHOOK_SECRET_PATH")),
        flux_internal_webhook_base=require_env("FLUX_INTERNAL_WEBHOOK_BASE"),
        flux_internal_webhook_secret=read_secret(require_env("FLUX_INTERNAL_WEBHOOK_SECRET_PATH")),
        argocd_webhook_url=require_env("ARGOCD_WEBHOOK_URL"),
        argocd_webhook_secret=read_secret(require_env("ARGOCD_WEBHOOK_SECRET_PATH")),
        rightsizing_webhook_url=require_env("RIGHTSIZING_WEBHOOK_URL"),
        rightsizing_webhook_secret=read_secret(require_env("RIGHTSIZING_WEBHOOK_SECRET_PATH")),
        ready_attempts=int(require_env("READY_ATTEMPTS")),
        ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
    )


class ForgejoClient:
    """Minimal stdlib HTTP JSON client for Forgejo REST API v1."""

    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        allow_404: bool = False,
    ) -> dict | list | None:
        """Send an HTTP JSON request to Forgejo and return decoded JSON or None on 204/404."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            "Authorization": self.auth_header,
        }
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
            if allow_404 and exc.code == 404:
                return None
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Forgejo {method} {path} failed ({exc.code}): {body}") from exc


def wait_for_ready(client: ForgejoClient, cfg: Config) -> None:
    """Poll Forgejo until HTTP API responds cleanly with admin authentication."""
    last_error = "no response"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            ver = client.request("GET", "/api/v1/version")
            user = client.request("GET", "/api/v1/user")
            if isinstance(ver, dict) and isinstance(user, dict) and user.get("username"):
                print(f"Forgejo healthy (version={ver.get('version')}) on attempt {attempt}", flush=True)
                return
            last_error = f"unexpected response: {ver}"
        except (urllib.error.URLError, RuntimeError, TimeoutError, OSError) as exc:
            last_error = str(exc)

        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Forgejo did not become ready after {cfg.ready_attempts} attempts: {last_error}")


def ensure_org(client: ForgejoClient, org_name: str) -> None:
    """Ensure the public organization exists."""
    existing = client.request("GET", f"/api/v1/orgs/{org_name}", allow_404=True)
    if existing is not None:
        print(f"Organization {org_name} already exists", flush=True)
        return

    client.request("POST", "/api/v1/orgs", {"username": org_name, "visibility": "public"})
    print(f"Created public organization {org_name}", flush=True)


def ensure_primary_repo(
    client: ForgejoClient,
    org_name: str,
    repo_name: str,
    seed_clone_addr: str,
    auth_username: str,
    auth_password: str,
    *,
    private: bool = False,
) -> None:
    """Ensure a primary writable repository exists, seeding from upstream when absent."""
    repo_path = f"/api/v1/repos/{org_name}/{repo_name}"
    existing = client.request("GET", repo_path, allow_404=True)
    if isinstance(existing, dict) and existing.get("empty") is True:
        client.request("DELETE", repo_path)
        print(f"Deleted empty orphaned repository {org_name}/{repo_name}", flush=True)
        existing = None

    if existing is None:
        client.request(
            "POST",
            "/api/v1/repos/migrate",
            {
                "auth_username": auth_username,
                "auth_password": auth_password,
                "clone_addr": seed_clone_addr,
                "mirror": False,
                "private": private,
                "repo_owner": org_name,
                "repo_name": repo_name,
                "service": "git",
            },
        )
        print(f"Seeded primary repository {org_name}/{repo_name} from {seed_clone_addr}", flush=True)
        return

    if not isinstance(existing, dict) or existing.get("mirror") is not False:
        raise RuntimeError(f"Repository {org_name}/{repo_name} must be a non-mirror primary repo")

    if bool(existing.get("private")) != private:
        client.request("PATCH", repo_path, {"private": private})
        visibility = "private" if private else "public"
        print(f"Updated visibility to {visibility} on {org_name}/{repo_name}", flush=True)
    else:
        print(f"Primary repository {org_name}/{repo_name} already exists", flush=True)


def ensure_scoped_bot_user(
    client: ForgejoClient,
    org_name: str,
    repo_name: str,
    username: str,
    password: str,
    email: str,
    full_name: str,
    *,
    permission: str = "write",
) -> None:
    """Ensure a scoped non-admin bot user exists with collaborator access on one repo."""
    existing = client.request("GET", f"/api/v1/users/{username}", allow_404=True)
    if existing is None:
        client.request(
            "POST",
            "/api/v1/admin/users",
            {
                "username": username,
                "email": email,
                "full_name": full_name,
                "password": password,
                "must_change_password": False,
                "restricted": True,
                "send_notify": False,
                "visibility": "limited",
            },
        )
        print(f"Created restricted Forgejo user {username}", flush=True)

    client.request(
        "PATCH",
        f"/api/v1/admin/users/{username}",
        {
            "login_name": username,
            "source_id": 0,
            "email": email,
            "full_name": full_name,
            "password": password,
            "must_change_password": False,
            "active": True,
            "admin": False,
            "prohibit_login": False,
            "restricted": True,
            "allow_create_organization": False,
            "max_repo_creation": 0,
            "visibility": "limited",
        },
    )
    print(f"Synchronized Forgejo user {username} settings and credentials", flush=True)

    client.request(
        "PUT",
        f"/api/v1/repos/{org_name}/{repo_name}/collaborators/{username}",
        {"permission": permission},
    )
    print(f"Granted {permission} collaborator access for {username} on {org_name}/{repo_name}", flush=True)


def ensure_branch_protection(
    client: ForgejoClient,
    org_name: str,
    repo_name: str,
    branch_name: str,
    whitelist_teams: tuple[str, ...],
    whitelist_usernames: tuple[str, ...],
) -> None:
    """Ensure direct pushes to the protected branch are restricted to authorized admins/owners."""
    repo_path = f"/api/v1/repos/{org_name}/{repo_name}"
    existing = client.request("GET", f"{repo_path}/branch_protections") or []
    match = next(
        (
            rule
            for rule in existing
            if isinstance(rule, dict) and (rule.get("rule_name") == branch_name or rule.get("branch_name") == branch_name)
        ),
        None,
    )
    payload = {
        "branch_name": branch_name,
        "rule_name": branch_name,
        "enable_push": True,
        "enable_push_whitelist": True,
        "push_whitelist_teams": list(whitelist_teams),
        "push_whitelist_usernames": list(whitelist_usernames),
        "push_whitelist_deploy_keys": False,
        "enable_merge_whitelist": False,
        "enable_force_push": False,
    }
    if match is None:
        client.request("POST", f"{repo_path}/branch_protections", payload)
        print(f"Created branch protection on {org_name}/{repo_name}:{branch_name}", flush=True)
        return

    rule_name = urllib.parse.quote(str(match.get("rule_name") or branch_name), safe="")
    client.request("PATCH", f"{repo_path}/branch_protections/{rule_name}", payload)
    print(f"Reconciled branch protection on {org_name}/{repo_name}:{branch_name}", flush=True)


def _find_push_mirror(client: ForgejoClient, repo_path: str, remote_address: str) -> dict | None:
    mirrors = client.request("GET", f"{repo_path}/push_mirrors") or []
    return next(
        (m for m in mirrors if isinstance(m, dict) and m.get("remote_address") == remote_address),
        None,
    )


def _sync_and_verify_push_mirror(
    client: ForgejoClient, repo_path: str, remote_address: str, prev_last_update: str
) -> tuple[dict | None, str]:
    client.request("POST", f"{repo_path}/push_mirrors-sync")
    latest: dict | None = None
    for _ in range(20):
        time.sleep(2)
        latest = _find_push_mirror(client, repo_path, remote_address)
        if latest is None:
            continue
        last_update = str(latest.get("last_update") or "")
        if last_update and last_update != "0001-01-01T00:00:00Z":
            if not prev_last_update or prev_last_update == "0001-01-01T00:00:00Z" or last_update != prev_last_update:
                return latest, str(latest.get("last_error") or "")
    last_error = str((latest or {}).get("last_error") or "sync did not update last_update within timeout")
    return latest, last_error


def ensure_push_mirror(
    client: ForgejoClient,
    org_name: str,
    repo_name: str,
    remote_url: str,
    remote_username: str,
    remote_token: str,
    interval: str,
) -> None:
    """Reconcile an HTTPS push mirror to GitHub and verify sync succeeds."""
    repo_path = f"/api/v1/repos/{org_name}/{repo_name}"
    existing = _find_push_mirror(client, repo_path, remote_url)

    def create_and_sync() -> None:
        client.request(
            "POST",
            f"{repo_path}/push_mirrors",
            {
                "remote_address": remote_url,
                "remote_username": remote_username,
                "remote_password": remote_token,
                "interval": interval,
                "sync_on_commit": True,
                "use_ssh": False,
            },
        )
        print(f"Created push mirror {org_name}/{repo_name} -> {remote_url}", flush=True)
        entry, last_error = _sync_and_verify_push_mirror(client, repo_path, remote_url, "")
        if last_error:
            raise RuntimeError(f"Push mirror sync failed for {org_name}/{repo_name} -> {remote_url}: {last_error}")
        last_update = (entry or {}).get("last_update")
        print(f"Verified push mirror sync for {org_name}/{repo_name} (last_update={last_update})", flush=True)

    settings_ok = (
        existing is not None
        and bool(existing.get("sync_on_commit")) is True
        and existing.get("interval") == interval
        and not (existing.get("last_error") or "")
    )
    if settings_ok and existing is not None:
        prev_update = str(existing.get("last_update") or "")
        entry, last_error = _sync_and_verify_push_mirror(client, repo_path, remote_url, prev_update)
        if not last_error:
            last_update = (entry or {}).get("last_update")
            print(f"Verified existing push mirror sync for {org_name}/{repo_name} (last_update={last_update})", flush=True)
            return
        print(f"Existing push mirror sync failed for {org_name}/{repo_name} ({last_error}); recreating", flush=True)

    if existing is not None:
        remote_name = urllib.parse.quote(str(existing["remote_name"]), safe="")
        client.request("DELETE", f"{repo_path}/push_mirrors/{remote_name}")
        print(f"Deleted stale push mirror {existing.get('remote_name')} on {org_name}/{repo_name}", flush=True)

    create_and_sync()


def flux_webhook_url(base_url: str, secret: str, receiver_name: str, receiver_namespace: str) -> str:
    """Compute Flux notification-controller's deterministic /hook/<sha256> endpoint URL."""
    digest = hashlib.sha256(f"{secret}{receiver_name}{receiver_namespace}".encode("utf-8")).hexdigest()
    return f"{base_url.rstrip('/')}/{digest}"


def ensure_push_webhook(
    client: ForgejoClient,
    org_name: str,
    repo_name: str,
    webhook_url: str,
    webhook_secret: str,
    *,
    match_prefix: str | None = None,
) -> None:
    """Reconcile a signed Forgejo push webhook matched by prefix or exact URL."""
    repo_path = f"/api/v1/repos/{org_name}/{repo_name}"
    safe_label = match_prefix or webhook_url
    hooks = client.request("GET", f"{repo_path}/hooks") or []

    def matches(hook: dict) -> bool:
        url = str((hook.get("config") or {}).get("url") or "")
        return url.startswith(match_prefix) if match_prefix is not None else url == webhook_url

    matching = [h for h in hooks if isinstance(h, dict) and matches(h)]
    for duplicate in matching[1:]:
        client.request("DELETE", f"{repo_path}/hooks/{duplicate['id']}")
        print(f"Deleted duplicate webhook id={duplicate['id']} on {org_name}/{repo_name}", flush=True)

    payload = {
        "type": "forgejo",
        "active": True,
        "events": ["push"],
        "config": {
            "url": webhook_url,
            "content_type": "json",
            "secret": webhook_secret,
        },
    }
    if not matching:
        created = client.request("POST", f"{repo_path}/hooks", payload)
        hook_id = (created or {}).get("id") if isinstance(created, dict) else None
        print(f"Created Forgejo push webhook id={hook_id} on {org_name}/{repo_name} -> {safe_label}", flush=True)
        return

    hook_id = matching[0]["id"]
    client.request("PATCH", f"{repo_path}/hooks/{hook_id}", payload)
    print(f"Reconciled Forgejo push webhook id={hook_id} on {org_name}/{repo_name} -> {safe_label}", flush=True)


def prune_stale_webhooks(client: ForgejoClient, org_name: str, repo_name: str, stale_prefix: str) -> None:
    """Delete legacy webhooks whose URL starts with a retired host prefix."""
    repo_path = f"/api/v1/repos/{org_name}/{repo_name}"
    hooks = client.request("GET", f"{repo_path}/hooks") or []
    for hook in hooks:
        if not isinstance(hook, dict):
            continue
        url = str((hook.get("config") or {}).get("url") or "")
        if url.startswith(stale_prefix):
            client.request("DELETE", f"{repo_path}/hooks/{hook['id']}")
            print(f"Deleted retired webhook id={hook['id']} on {org_name}/{repo_name}", flush=True)


def main() -> int:
    """Run Forgejo bootstrap reconciliation."""
    cfg = load_config()
    client = ForgejoClient(cfg.api_base, cfg.admin_username, cfg.admin_password)
    wait_for_ready(client, cfg)
    ensure_org(client, cfg.org_name)
    ensure_primary_repo(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.homelab_seed_clone_addr,
        cfg.homelab_push_mirror_username,
        cfg.homelab_push_mirror_token,
        private=True,
    )
    ensure_primary_repo(
        client,
        cfg.org_name,
        cfg.artifacts_repo_name,
        cfg.artifacts_seed_clone_addr,
        cfg.artifacts_push_mirror_username,
        cfg.artifacts_push_mirror_token,
        private=True,
    )
    for repo in (cfg.homelab_repo_name, cfg.artifacts_repo_name):
        prune_stale_webhooks(client, cfg.org_name, repo, "https://webhooks.dmz.tenants.platform.kube.internal.jackie.gg/")
    ensure_scoped_bot_user(
        client,
        cfg.org_name,
        cfg.artifacts_repo_name,
        cfg.ci_username,
        cfg.ci_password,
        cfg.ci_email,
        "Artifacts CI Bot",
    )
    ensure_scoped_bot_user(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.ci_username,
        cfg.ci_password,
        cfg.ci_email,
        "Artifacts CI Bot",
        permission="read",
    )
    ensure_scoped_bot_user(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.rightsizing_bot_username,
        cfg.rightsizing_bot_password,
        cfg.rightsizing_bot_email,
        "Rightsizing PR Bot",
    )
    ensure_scoped_bot_user(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.flux_reader_username,
        cfg.flux_reader_password,
        cfg.flux_reader_email,
        "Flux GitOps Reader",
        permission="read",
    )
    ensure_scoped_bot_user(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.argocd_reader_username,
        cfg.argocd_reader_password,
        cfg.argocd_reader_email,
        "Argo CD GitOps Reader",
        permission="read",
    )
    ensure_branch_protection(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.homelab_protected_branch,
        cfg.homelab_push_whitelist_teams,
        (cfg.admin_username,),
    )
    ensure_push_mirror(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.homelab_push_mirror_url,
        cfg.homelab_push_mirror_username,
        cfg.homelab_push_mirror_token,
        cfg.homelab_push_mirror_interval,
    )
    ensure_push_mirror(
        client,
        cfg.org_name,
        cfg.artifacts_repo_name,
        cfg.artifacts_push_mirror_url,
        cfg.artifacts_push_mirror_username,
        cfg.artifacts_push_mirror_token,
        cfg.artifacts_push_mirror_interval,
    )
    ensure_push_webhook(
        client,
        cfg.org_name,
        cfg.artifacts_repo_name,
        cfg.artifacts_webhook_url,
        cfg.artifacts_webhook_secret,
    )
    platform_flux_url = flux_webhook_url(
        cfg.flux_platform_webhook_base,
        cfg.flux_platform_webhook_secret,
        cfg.flux_receiver_name,
        cfg.flux_receiver_namespace,
    )
    ensure_push_webhook(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        platform_flux_url,
        cfg.flux_platform_webhook_secret,
        match_prefix=f"{cfg.flux_platform_webhook_base.rstrip('/')}/",
    )
    internal_flux_url = flux_webhook_url(
        cfg.flux_internal_webhook_base,
        cfg.flux_internal_webhook_secret,
        cfg.flux_receiver_name,
        cfg.flux_receiver_namespace,
    )
    ensure_push_webhook(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        internal_flux_url,
        cfg.flux_internal_webhook_secret,
        match_prefix=f"{cfg.flux_internal_webhook_base.rstrip('/')}/",
    )
    ensure_push_webhook(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.argocd_webhook_url,
        cfg.argocd_webhook_secret,
    )
    ensure_push_webhook(
        client,
        cfg.org_name,
        cfg.homelab_repo_name,
        cfg.rightsizing_webhook_url,
        cfg.rightsizing_webhook_secret,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
