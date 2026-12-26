#!/usr/bin/env python3
"""Sync Talos CAPI secrets bundle and tenant Kubernetes bootstrap token idempotently."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
import time
import urllib.error
import urllib.request


CONTENT_TYPE_JSON = "application/json"
CONTENT_TYPE_STRATEGIC_PATCH = "application/strategic-merge-patch+json"
CLUSTER_NAME_LABEL = "cluster.x-k8s.io/cluster-name"
BOOTSTRAP_TOKEN_TYPE = "bootstrap.kubernetes.io/token"
RBAC_API_GROUP = "rbac.authorization.k8s.io"
RBAC_BINDINGS_PATH = f"/apis/{RBAC_API_GROUP}/v1/clusterrolebindings"
RBAC_DEFAULT_ROLES_PATH = f"/apis/{RBAC_API_GROUP}/v1/namespaces/default/roles"
RBAC_DEFAULT_ROLEBINDINGS_PATH = f"/apis/{RBAC_API_GROUP}/v1/namespaces/default/rolebindings"
KUBE_CERT_SECTIONS = ("etcd", "k8s", "k8saggregator")
TLS_KEYS = ("tls.crt", "tls.key")
TALOS_SECRET_KEYS = (
    "token",
    "bootstrap_token_id",
    "bootstrap_token_secret",
    "cluster_id",
    "cluster_secret",
)


def require_env(name: str) -> str:
    """Return a non-empty environment variable or raise a clear error."""
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded exclusively from environment variables."""

    cluster_name: str
    namespace: str
    mgmt_api_base: str
    sa_token_path: Path
    sa_ca_path: Path
    ca_secret_name: str
    kubeconfig_secret_name: str
    kubeconfig_key: str
    talos_ca_secret_name: str
    talos_secrets_name: str
    talos_bundle_secret_name: str
    bootstrap_namespace: str
    bootstrap_auth_group: str
    bootstrap_token_ttl_hours: int
    tmp_dir: Path
    ready_attempts: int
    ready_interval_seconds: int

    @classmethod
    def from_env(cls) -> Config:
        """Load runtime configuration from container environment variables."""
        return cls(
            cluster_name=require_env("CLUSTER_NAME"),
            namespace=require_env("NAMESPACE"),
            mgmt_api_base=require_env("MGMT_API_BASE").rstrip("/"),
            sa_token_path=Path(require_env("SA_TOKEN_PATH")),
            sa_ca_path=Path(require_env("SA_CA_PATH")),
            ca_secret_name=require_env("CA_SECRET_NAME"),
            kubeconfig_secret_name=require_env("KUBECONFIG_SECRET_NAME"),
            kubeconfig_key=require_env("KUBECONFIG_KEY"),
            talos_ca_secret_name=require_env("TALOS_CA_SECRET_NAME"),
            talos_secrets_name=require_env("TALOS_SECRETS_NAME"),
            talos_bundle_secret_name=require_env("TALOS_BUNDLE_SECRET_NAME"),
            bootstrap_namespace=require_env("BOOTSTRAP_NAMESPACE"),
            bootstrap_auth_group=require_env("BOOTSTRAP_AUTH_GROUP"),
            bootstrap_token_ttl_hours=int(require_env("BOOTSTRAP_TOKEN_TTL_HOURS")),
            tmp_dir=Path(require_env("TMPDIR")),
            ready_attempts=int(require_env("READY_ATTEMPTS")),
            ready_interval_seconds=int(require_env("READY_INTERVAL_SECONDS")),
        )


def b64_encode(text: str) -> str:
    """Base64-encode UTF-8 text into an ASCII string."""
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def b64_decode(encoded: str) -> str:
    """Decode a base64 ASCII value into trimmed UTF-8 text."""
    return base64.b64decode(encoded).decode("utf-8").strip()


def render_yaml(mapping: dict[str, object], indent: int = 0) -> str:
    """Serialize a nested dict of strings into clean 2-space indented YAML."""
    lines: list[str] = []
    prefix = " " * indent
    for key, value in mapping.items():
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            lines.append(render_yaml(value, indent + 2))
        else:
            lines.append(f"{prefix}{key}: {value}")
    return "\n".join(lines)


class KubeClient:
    """Minimal stdlib Kubernetes HTTP API client."""

    def __init__(self, base_url: str, ssl_context: ssl.SSLContext, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.ssl_context = ssl_context
        self.token = token

    @classmethod
    def in_cluster(cls, cfg: Config) -> KubeClient:
        """Build a client authenticated with ServiceAccount token and cluster CA."""
        token = cfg.sa_token_path.read_text(encoding="utf-8").strip()
        ctx = ssl.create_default_context(cafile=str(cfg.sa_ca_path))
        return cls(cfg.mgmt_api_base, ctx, token=token)

    @staticmethod
    def secret_path(namespace: str, name: str | None = None) -> str:
        """Return the API path for Secrets in a namespace or a named Secret."""
        base = f"/api/v1/namespaces/{namespace}/secrets"
        return f"{base}/{name}" if name else base

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        content_type: str = CONTENT_TYPE_JSON,
    ) -> tuple[int, dict | str | None]:
        """Send an HTTP request to the Kubernetes API and return (status, parsed body)."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {"Accept": CONTENT_TYPE_JSON}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = content_type
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.ssl_context, timeout=20) as resp:
                raw = resp.read().decode("utf-8").strip()
                if not raw:
                    return resp.status, None
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace").strip()
            try:
                return exc.code, json.loads(raw)
            except json.JSONDecodeError:
                return exc.code, raw

    def get_secret(self, namespace: str, name: str) -> dict | None:
        """Return a Secret dict if present or None on HTTP 404."""
        status, body = self.request("GET", self.secret_path(namespace, name))
        if status == 404:
            return None
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(f"GET secret {namespace}/{name} failed ({status}): {body}")
        return body

    def upsert_secret(
        self,
        namespace: str,
        name: str,
        encoded_data: dict[str, str],
        *,
        secret_type: str = "Opaque",
        labels: dict[str, str] | None = None,
        skip_if_unchanged: bool = False,
    ) -> None:
        """Idempotently create or update a Kubernetes Secret."""
        existing = self.get_secret(namespace, name)
        if existing is None:
            metadata: dict[str, object] = {"name": name, "namespace": namespace}
            if labels:
                metadata["labels"] = labels
            body = {
                "apiVersion": "v1",
                "kind": "Secret",
                "metadata": metadata,
                "type": secret_type,
                "data": encoded_data,
            }
            status, resp = self.request("POST", self.secret_path(namespace), body)
            if status not in (200, 201):
                raise RuntimeError(f"POST secret {namespace}/{name} failed ({status}): {resp}")
            print(f"Created Secret {namespace}/{name}", flush=True)
            return

        current_data = existing.get("data") or {}
        if skip_if_unchanged and all(current_data.get(k) == v for k, v in encoded_data.items()):
            print(f"Secret {namespace}/{name} already up to date", flush=True)
            return

        patch: dict[str, object] = {"data": encoded_data}
        if labels:
            patch["metadata"] = {"labels": labels}
        status, resp = self.request(
            "PATCH",
            self.secret_path(namespace, name),
            patch,
            content_type=CONTENT_TYPE_STRATEGIC_PATCH,
        )
        if status != 200:
            raise RuntimeError(f"PATCH secret {namespace}/{name} failed ({status}): {resp}")
        print(f"Updated Secret {namespace}/{name}", flush=True)


def wait_for_secrets(mgmt: KubeClient, cfg: Config) -> dict[str, dict]:
    """Poll until all Kamaji, cert-manager, and ESO input Secrets exist."""
    required = {
        cfg.ca_secret_name: TLS_KEYS,
        cfg.kubeconfig_secret_name: (cfg.kubeconfig_key,),
        cfg.talos_ca_secret_name: TLS_KEYS,
        cfg.talos_secrets_name: TALOS_SECRET_KEYS,
    }

    last_missing = list(required)
    for attempt in range(1, cfg.ready_attempts + 1):
        resolved: dict[str, dict] = {}
        missing: list[str] = []
        for name, keys in required.items():
            sec = mgmt.get_secret(cfg.namespace, name)
            data = (sec or {}).get("data") or {}
            if sec is None or any(not data.get(k) for k in keys):
                missing.append(name)
            else:
                resolved[name] = sec
        if not missing:
            print(f"All required management secrets present on attempt {attempt}", flush=True)
            return resolved
        last_missing = missing
        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)

    raise RuntimeError(f"Timed out waiting for management secrets: {', '.join(last_missing)}")


def build_talos_bundle_yaml(secrets_map: dict[str, dict], cfg: Config) -> str:
    """Construct a Talos v1.14 secrets.Bundle YAML string from management Secrets."""
    k8s_ca_data = secrets_map[cfg.ca_secret_name]["data"]
    talos_ca_data = secrets_map[cfg.talos_ca_secret_name]["data"]
    talos_sec_data = secrets_map[cfg.talos_secrets_name]["data"]

    cluster_id = b64_decode(talos_sec_data["cluster_id"])
    cluster_secret = b64_decode(talos_sec_data["cluster_secret"])
    # Derive a stable 32-byte key for Talos secrets.Bundle validation; Kamaji manages etcd.
    secretbox_digest = hashlib.sha256(f"secretbox:{cluster_secret}".encode("utf-8")).digest()
    secretbox_key = base64.b64encode(secretbox_digest).decode("ascii")
    trustd_token = b64_decode(talos_sec_data["token"])
    bootstrap_token = (
        f"{b64_decode(talos_sec_data['bootstrap_token_id'])}."
        f"{b64_decode(talos_sec_data['bootstrap_token_secret'])}"
    )

    k8s_pair = {"crt": k8s_ca_data["tls.crt"], "key": k8s_ca_data["tls.key"]}
    certs = {section: dict(k8s_pair) for section in KUBE_CERT_SECTIONS}
    certs["k8sserviceaccount"] = {"key": k8s_ca_data["tls.key"]}
    certs["os"] = {"crt": talos_ca_data["tls.crt"], "key": talos_ca_data["tls.key"]}

    bundle = {
        "cluster": {"id": cluster_id, "secret": cluster_secret},
        "secrets": {
            "bootstraptoken": bootstrap_token,
            "secretboxencryptionsecret": secretbox_key,
        },
        "trustdinfo": {"token": trustd_token},
        "certs": certs,
    }
    return render_yaml(bundle) + "\n"


def extract_kubeconfig_field(text: str, field: str) -> str:
    """Extract a scalar YAML field from Kamaji's single-context admin kubeconfig."""
    match = re.search(rf"^\s*{re.escape(field)}:\s*['\"]?([^'\"\s#]+)['\"]?", text, re.MULTILINE)
    if not match:
        raise RuntimeError(f"Missing {field} in Kamaji admin kubeconfig")
    return match.group(1)


def tenant_client_from_kubeconfig(kubeconfig_text: str, workdir: Path) -> KubeClient:
    """Build an mTLS KubeClient targeting the tenant API server."""
    stripped = kubeconfig_text.lstrip()
    if stripped.startswith("{"):
        parsed = json.loads(stripped)
        cluster_obj = parsed["clusters"][0]["cluster"]
        user_obj = parsed["users"][0]["user"]
        server = cluster_obj["server"]
        ca_b64 = cluster_obj["certificate-authority-data"]
        cert_b64 = user_obj["client-certificate-data"]
        key_b64 = user_obj["client-key-data"]
    else:
        server = extract_kubeconfig_field(kubeconfig_text, "server")
        ca_b64 = extract_kubeconfig_field(kubeconfig_text, "certificate-authority-data")
        cert_b64 = extract_kubeconfig_field(kubeconfig_text, "client-certificate-data")
        key_b64 = extract_kubeconfig_field(kubeconfig_text, "client-key-data")

    ca_path = workdir / "ca.crt"
    cert_path = workdir / "client.crt"
    key_path = workdir / "client.key"
    ca_path.write_bytes(base64.b64decode(ca_b64))
    cert_path.write_bytes(base64.b64decode(cert_b64))
    key_path.write_bytes(base64.b64decode(key_b64))

    ctx = ssl.create_default_context(cafile=str(ca_path))
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    return KubeClient(server, ctx)


def wait_for_tenant_ready(tenant: KubeClient, cfg: Config) -> None:
    """Poll the tenant /readyz endpoint until HTTP 200."""
    last_err = "not attempted"
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            status, body = tenant.request("GET", "/readyz")
            if status == 200:
                print(f"Tenant API server /readyz healthy on attempt {attempt}", flush=True)
                return
            last_err = f"status={status} body={body}"
        except (urllib.error.URLError, ssl.SSLError, TimeoutError, OSError) as exc:
            last_err = str(exc)
        if attempt < cfg.ready_attempts:
            time.sleep(cfg.ready_interval_seconds)
    raise RuntimeError(f"Tenant API server did not become ready: {last_err}")


def sync_tenant_bootstrap_token(tenant: KubeClient, cfg: Config, token_id: str, token_secret: str) -> None:
    """Ensure the tenant bootstrap token Secret exists with a refreshed expiration."""
    expiration = (
        datetime.now(timezone.utc) + timedelta(hours=cfg.bootstrap_token_ttl_hours)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_fields = {
        "token-id": token_id,
        "token-secret": token_secret,
        "expiration": expiration,
        "usage-bootstrap-authentication": "true",
        "usage-bootstrap-signing": "true",
        "auth-extra-groups": cfg.bootstrap_auth_group,
    }
    tenant.upsert_secret(
        cfg.bootstrap_namespace,
        f"bootstrap-token-{token_id}",
        {k: b64_encode(v) for k, v in raw_fields.items()},
        secret_type=BOOTSTRAP_TOKEN_TYPE,
    )


def _ensure_rbac_resource(
    tenant: KubeClient,
    collection_path: str,
    kind_label: str,
    name: str,
    payload: dict[str, object],
) -> None:
    """Create a tenant RBAC resource idempotently if missing."""
    status, body = tenant.request("GET", f"{collection_path}/{name}")
    if status == 200:
        return
    if status != 404:
        raise RuntimeError(f"GET tenant {kind_label} {name} failed ({status}): {body}")
    c_status, c_body = tenant.request("POST", collection_path, payload)
    if c_status not in (200, 201, 409):
        raise RuntimeError(f"POST tenant {kind_label} {name} failed ({c_status}): {c_body}")
    print(f"Ensured tenant {kind_label} {name}", flush=True)


def ensure_tenant_bootstrap_rbac(tenant: KubeClient, cfg: Config) -> None:
    """Ensure kubelet TLS bootstrap, auto-approval, and node EndpointSlice RBAC exist."""
    bindings = (
        ("kubeadm:kubelet-bootstrap", "system:node-bootstrapper", cfg.bootstrap_auth_group),
        (
            "kubeadm:node-autoapprove-bootstrap",
            "system:certificates.k8s.io:certificatesigningrequests:nodeclient",
            cfg.bootstrap_auth_group,
        ),
        (
            "kubeadm:node-autoapprove-certificate-rotation",
            "system:certificates.k8s.io:certificatesigningrequests:selfnodeclient",
            "system:nodes",
        ),
    )
    for name, role_name, group_name in bindings:
        payload = {
            "apiVersion": f"{RBAC_API_GROUP}/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": name},
            "roleRef": {"apiGroup": RBAC_API_GROUP, "kind": "ClusterRole", "name": role_name},
            "subjects": [{"apiGroup": RBAC_API_GROUP, "kind": "Group", "name": group_name}],
        }
        _ensure_rbac_resource(tenant, RBAC_BINDINGS_PATH, "ClusterRoleBinding", name, payload)

    # Talos k8s.EndpointController watches default/kubernetes EndpointSlice via field selector.
    talos_nodes_role = "system:talos-nodes"
    _ensure_rbac_resource(
        tenant,
        RBAC_DEFAULT_ROLES_PATH,
        "Role default",
        talos_nodes_role,
        {
            "apiVersion": f"{RBAC_API_GROUP}/v1",
            "kind": "Role",
            "metadata": {"name": talos_nodes_role, "namespace": "default"},
            "rules": [
                {
                    "apiGroups": ["discovery.k8s.io"],
                    "resources": ["endpointslices"],
                    "resourceNames": ["kubernetes"],
                    "verbs": ["get", "list", "watch"],
                }
            ],
        },
    )
    _ensure_rbac_resource(
        tenant,
        RBAC_DEFAULT_ROLEBINDINGS_PATH,
        "RoleBinding default",
        talos_nodes_role,
        {
            "apiVersion": f"{RBAC_API_GROUP}/v1",
            "kind": "RoleBinding",
            "metadata": {"name": talos_nodes_role, "namespace": "default"},
            "roleRef": {"apiGroup": RBAC_API_GROUP, "kind": "Role", "name": talos_nodes_role},
            "subjects": [{"apiGroup": RBAC_API_GROUP, "kind": "Group", "name": "system:nodes"}],
        },
    )


def main() -> int:
    """Reconcile management Talos bundle Secret and tenant bootstrap token + RBAC."""
    cfg = Config.from_env()
    mgmt = KubeClient.in_cluster(cfg)
    secrets_map = wait_for_secrets(mgmt, cfg)

    bundle_yaml = build_talos_bundle_yaml(secrets_map, cfg)
    mgmt.upsert_secret(
        cfg.namespace,
        cfg.talos_bundle_secret_name,
        {"bundle": b64_encode(bundle_yaml)},
        labels={CLUSTER_NAME_LABEL: cfg.cluster_name},
        skip_if_unchanged=True,
    )

    talos_sec_data = secrets_map[cfg.talos_secrets_name]["data"]
    token_id = b64_decode(talos_sec_data["bootstrap_token_id"])
    token_secret = b64_decode(talos_sec_data["bootstrap_token_secret"])
    kubeconfig_text = b64_decode(secrets_map[cfg.kubeconfig_secret_name]["data"][cfg.kubeconfig_key])

    with tempfile.TemporaryDirectory(dir=str(cfg.tmp_dir)) as tmp:
        tenant = tenant_client_from_kubeconfig(kubeconfig_text, Path(tmp))
        wait_for_tenant_ready(tenant, cfg)
        sync_tenant_bootstrap_token(tenant, cfg, token_id, token_secret)
        ensure_tenant_bootstrap_rbac(tenant, cfg)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
