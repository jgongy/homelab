#!/usr/bin/env python3
"""Read-only multi-cluster Kubernetes MCP server authenticated by Authentik OAuth 2.0."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

SUPPORTED_CLUSTERS = ("platform", "internal", "dmz", "oci")
FORBIDDEN_RESOURCES = frozenset({"secret", "secrets", "sec"})
IDENT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,252}$")
API_VERSION_RE = re.compile(r"^(?:[a-z0-9.-]+/)?v[0-9]+(?:(?:alpha|beta)[0-9]+)?$")
SUPPORTED_MCP_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_BODY_BYTES = 262_144
MAX_OUTPUT_BYTES = 65_536
MAX_LOG_LINES = 500
MAX_EVENTS_LIMIT = 200
ALL_READONLY_GROUPS = frozenset(
    {"readonly-admins", *(f"readonly-admins-{c}" for c in SUPPORTED_CLUSTERS)}
)

# Unambiguous resource aliases -> (api_version, plural, namespaced)
RESOURCE_MAP: dict[str, tuple[str, str, bool]] = {
    "pods": ("v1", "pods", True),
    "po": ("v1", "pods", True),
    "services": ("v1", "services", True),
    "svc": ("v1", "services", True),
    "endpoints": ("v1", "endpoints", True),
    "ep": ("v1", "endpoints", True),
    "configmaps": ("v1", "configmaps", True),
    "cm": ("v1", "configmaps", True),
    "events": ("v1", "events", True),
    "ev": ("v1", "events", True),
    "persistentvolumeclaims": ("v1", "persistentvolumeclaims", True),
    "pvc": ("v1", "persistentvolumeclaims", True),
    "serviceaccounts": ("v1", "serviceaccounts", True),
    "sa": ("v1", "serviceaccounts", True),
    "resourcequotas": ("v1", "resourcequotas", True),
    "limitranges": ("v1", "limitranges", True),
    "nodes": ("v1", "nodes", False),
    "no": ("v1", "nodes", False),
    "namespaces": ("v1", "namespaces", False),
    "ns": ("v1", "namespaces", False),
    "persistentvolumes": ("v1", "persistentvolumes", False),
    "pv": ("v1", "persistentvolumes", False),
    "deployments": ("apps/v1", "deployments", True),
    "deploy": ("apps/v1", "deployments", True),
    "daemonsets": ("apps/v1", "daemonsets", True),
    "ds": ("apps/v1", "daemonsets", True),
    "statefulsets": ("apps/v1", "statefulsets", True),
    "sts": ("apps/v1", "statefulsets", True),
    "replicasets": ("apps/v1", "replicasets", True),
    "rs": ("apps/v1", "replicasets", True),
    "jobs": ("batch/v1", "jobs", True),
    "cronjobs": ("batch/v1", "cronjobs", True),
    "cj": ("batch/v1", "cronjobs", True),
    "ingresses": ("networking.k8s.io/v1", "ingresses", True),
    "ing": ("networking.k8s.io/v1", "ingresses", True),
    "networkpolicies": ("networking.k8s.io/v1", "networkpolicies", True),
    "netpol": ("networking.k8s.io/v1", "networkpolicies", True),
    "endpointslices": ("discovery.k8s.io/v1", "endpointslices", True),
    "storageclasses": ("storage.k8s.io/v1", "storageclasses", False),
    "sc": ("storage.k8s.io/v1", "storageclasses", False),
    "poddisruptionbudgets": ("policy/v1", "poddisruptionbudgets", True),
    "pdb": ("policy/v1", "poddisruptionbudgets", True),
    "horizontalpodautoscalers": ("autoscaling/v2", "horizontalpodautoscalers", True),
    "hpa": ("autoscaling/v2", "horizontalpodautoscalers", True),
    "clusterroles": ("rbac.authorization.k8s.io/v1", "clusterroles", False),
    "clusterrolebindings": ("rbac.authorization.k8s.io/v1", "clusterrolebindings", False),
    "roles": ("rbac.authorization.k8s.io/v1", "roles", True),
    "rolebindings": ("rbac.authorization.k8s.io/v1", "rolebindings", True),
    "validatingadmissionpolicies": ("admissionregistration.k8s.io/v1", "validatingadmissionpolicies", False),
    "customresourcedefinitions": ("apiextensions.k8s.io/v1", "customresourcedefinitions", False),
    "crd": ("apiextensions.k8s.io/v1", "customresourcedefinitions", False),
    "crds": ("apiextensions.k8s.io/v1", "customresourcedefinitions", False),
    "gitrepositories": ("source.toolkit.fluxcd.io/v1", "gitrepositories", True),
    "kustomizations": ("kustomize.toolkit.fluxcd.io/v1", "kustomizations", True),
    "helmreleases": ("helm.toolkit.fluxcd.io/v2", "helmreleases", True),
    "helmrepositories": ("source.toolkit.fluxcd.io/v1", "helmrepositories", True),
    "fluxinstances": ("fluxcd.controlplane.io/v1", "fluxinstances", True),
    "ciliumnetworkpolicies": ("cilium.io/v2", "ciliumnetworkpolicies", True),
    "cnp": ("cilium.io/v2", "ciliumnetworkpolicies", True),
    "ciliumclusterwidenetworkpolicies": ("cilium.io/v2", "ciliumclusterwidenetworkpolicies", False),
    "ccnp": ("cilium.io/v2", "ciliumclusterwidenetworkpolicies", False),
    "tracingpolicies": ("cilium.io/v1alpha1", "tracingpolicies", False),
    "tp": ("cilium.io/v1alpha1", "tracingpolicies", False),
    "tracingpoliciesnamespaced": ("cilium.io/v1alpha1", "tracingpoliciesnamespaced", True),
    "gateways": ("gateway.networking.k8s.io/v1", "gateways", True),
    "httproutes": ("gateway.networking.k8s.io/v1", "httproutes", True),
    "certificates": ("cert-manager.io/v1", "certificates", True),
    "cert": ("cert-manager.io/v1", "certificates", True),
    "certificaterequests": ("cert-manager.io/v1", "certificaterequests", True),
    "issuers": ("cert-manager.io/v1", "issuers", True),
    "clusterissuers": ("cert-manager.io/v1", "clusterissuers", False),
    "bundles": ("trust.cert-manager.io/v1alpha1", "bundles", False),
    "externalsecrets": ("external-secrets.io/v1", "externalsecrets", True),
    "pushsecrets": ("external-secrets.io/v1alpha1", "pushsecrets", True),
    "secretstores": ("external-secrets.io/v1", "secretstores", True),
    "clustersecretstores": ("external-secrets.io/v1", "clustersecretstores", False),
    "randomsecrets": ("redhatcop.redhat.io/v1alpha1", "randomsecrets", True),
    "tenantcontrolplanes": ("kamaji.clastix.io/v1alpha1", "tenantcontrolplanes", True),
    "tcp": ("kamaji.clastix.io/v1alpha1", "tenantcontrolplanes", True),
    "applications": ("argoproj.io/v1alpha1", "applications", True),
    "workflows": ("argoproj.io/v1alpha1", "workflows", True),
}


@dataclass(frozen=True)
class ServerConfig:
    """Runtime settings loaded from environment variables."""

    listen_host: str = "::"
    listen_port: int = 8080
    public_url: str = "https://mcp.platform.kube.internal.jackie.gg/mcp"
    issuer: str = "https://authentik.platform.kube.internal.jackie.gg/application/o/homelab-mcp/"
    audience: str = "homelab-mcp"
    authentik_host: str = "authentik.platform.kube.internal.jackie.gg"
    authentik_userinfo_url: str = "http://authentik-server.authentik.svc.cluster.local:9000/application/o/userinfo/"
    max_token_ttl_seconds: int = 36000
    clock_skew_seconds: int = 60
    userinfo_cache_seconds: int = 30
    cert_dir: str = "/etc/homelab-mcp/certs"
    platform_vm_url: str = "http://vmauth-vm-query.monitoring.svc.cluster.local:8427"
    platform_alertmanager_url: str = "http://vmalertmanager-vm.monitoring.svc.cluster.local:9093"
    stdio_groups: tuple[str, ...] = ()

    @classmethod
    def from_env(cls) -> "ServerConfig":
        """Build ServerConfig from environment variables."""
        raw_groups = os.environ.get("MCP_STDIO_GROUPS", "").strip()
        groups = tuple(g.strip() for g in raw_groups.split(",") if g.strip())
        return cls(
            listen_host=os.environ.get("MCP_LISTEN_HOST", "::"),
            listen_port=int(os.environ.get("MCP_LISTEN_PORT", "8080")),
            public_url=os.environ.get("MCP_PUBLIC_URL", "https://mcp.platform.kube.internal.jackie.gg/mcp"),
            issuer=os.environ.get(
                "MCP_ISSUER",
                "https://authentik.platform.kube.internal.jackie.gg/application/o/homelab-mcp/",
            ),
            audience=os.environ.get("MCP_AUDIENCE", "homelab-mcp"),
            authentik_host=os.environ.get("MCP_AUTHENTIK_HOST", "authentik.platform.kube.internal.jackie.gg"),
            authentik_userinfo_url=os.environ.get(
                "MCP_AUTHENTIK_USERINFO_URL",
                "http://authentik-server.authentik.svc.cluster.local:9000/application/o/userinfo/",
            ),
            max_token_ttl_seconds=int(os.environ.get("MCP_MAX_TOKEN_TTL_SECONDS", "36000")),
            clock_skew_seconds=int(os.environ.get("MCP_CLOCK_SKEW_SECONDS", "60")),
            userinfo_cache_seconds=int(os.environ.get("MCP_USERINFO_CACHE_SECONDS", "30")),
            cert_dir=os.environ.get("MCP_CERT_DIR", "/etc/homelab-mcp/certs"),
            platform_vm_url=os.environ.get(
                "MCP_PLATFORM_VM_URL",
                "http://vmauth-vm-query.monitoring.svc.cluster.local:8427",
            ),
            platform_alertmanager_url=os.environ.get(
                "MCP_PLATFORM_ALERTMANAGER_URL",
                "http://vmalertmanager-vm.monitoring.svc.cluster.local:9093",
            ),
            stdio_groups=groups,
        )

    @property
    def protected_resource_metadata_url(self) -> str:
        """Compute RFC 9728 Protected Resource Metadata URL from public_url."""
        parsed = urllib.parse.urlsplit(self.public_url)
        return f"{parsed.scheme}://{parsed.netloc}/.well-known/oauth-protected-resource"


@dataclass(frozen=True)
class AuthContext:
    """Verified caller identity and authorized group set."""

    user: str
    groups: frozenset[str]
    exp: int

    def allows_cluster(self, cluster: str) -> bool:
        """Return True if the caller belongs to readonly-admins or readonly-admins-<cluster>."""
        return "readonly-admins" in self.groups or f"readonly-admins-{cluster}" in self.groups


class AuthError(Exception):
    """HTTP authentication or authorization failure."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ToolInputError(Exception):
    """Invalid or forbidden tool argument error."""


def audit_log(event: dict[str, Any]) -> None:
    """Emit a single-line structured JSON audit log to stdout without tokens."""
    payload = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **event}
    print(json.dumps(payload, separators=(",", ":")), flush=True)


def _decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode base64url JWT claims; signature and revocation are checked via Authentik /userinfo."""
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise AuthError(401, "invalid_token", "Bearer token is not a JWT")
    padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        claims = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise AuthError(401, "invalid_token", "Malformed JWT payload") from exc
    if not isinstance(claims, dict):
        raise AuthError(401, "invalid_token", "JWT claims must be a JSON object")
    return claims


class AuthValidator:
    """Validates Authentik OAuth Bearer tokens, temporary TTL bounds, and groups."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, AuthContext]] = {}

    def _fetch_userinfo(self, token: str) -> dict[str, Any]:
        req = urllib.request.Request(
            self.config.authentik_userinfo_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Host": self.config.authentik_host,
                "X-Forwarded-Proto": "https",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status != 200:
                    raise AuthError(401, "invalid_token", f"Authentik userinfo HTTP {resp.status}")
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise AuthError(401, "invalid_token", f"Authentik userinfo rejected token ({exc.code})") from exc
        except urllib.error.URLError as exc:
            raise AuthError(503, "temporarily_unavailable", f"Authentik userinfo unreachable: {exc.reason}") from exc

    def validate_bearer(self, auth_header: str | None) -> AuthContext:
        """Validate Bearer header claims, TTL limit, live Authentik userinfo, and group membership."""
        if not auth_header or not auth_header.startswith("Bearer "):
            raise AuthError(401, "", "Missing Bearer authorization header")
        token = auth_header[7:].strip()
        if not token:
            raise AuthError(401, "invalid_token", "Empty Bearer token")

        now = time.time()
        claims = _decode_jwt_payload(token)

        iss = str(claims.get("iss") or "").rstrip("/")
        if iss != self.config.issuer.rstrip("/"):
            raise AuthError(401, "invalid_token", "Untrusted token issuer")

        aud = claims.get("aud")
        valid_aud = (
            aud == self.config.audience
            if isinstance(aud, str)
            else isinstance(aud, list) and self.config.audience in aud
        )
        if not valid_aud:
            raise AuthError(401, "invalid_token", "Token audience mismatch")

        exp = claims.get("exp")
        iat = claims.get("iat")
        if not isinstance(exp, (int, float)) or not isinstance(iat, (int, float)):
            raise AuthError(401, "invalid_token", "Token missing exp or iat claims")
        if exp <= now:
            raise AuthError(401, "invalid_token", "Access token expired")
        if exp - iat > self.config.max_token_ttl_seconds + self.config.clock_skew_seconds:
            raise AuthError(401, "invalid_token", "Access token exceeds maximum allowed temporary TTL")

        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._lock:
            cached = self._cache.get(digest)
            if cached and cached[0] > now:
                ctx = cached[1]
                if not (ctx.groups & ALL_READONLY_GROUPS):
                    raise AuthError(403, "insufficient_scope", "User lacks readonly-admins* group")
                return ctx

        info = self._fetch_userinfo(token)
        raw_groups = info.get("groups") or []
        if not isinstance(raw_groups, list):
            raw_groups = []
        groups = frozenset(str(g) for g in raw_groups if g)
        user = str(info.get("preferred_username") or info.get("email") or info.get("sub") or claims.get("sub") or "unknown")
        ctx = AuthContext(user=user, groups=groups, exp=int(exp))

        cache_until = min(float(exp), now + max(0, self.config.userinfo_cache_seconds))
        with self._lock:
            if len(self._cache) >= 128:
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
                if len(self._cache) >= 128:
                    self._cache.clear()
            if cache_until > now:
                self._cache[digest] = (cache_until, ctx)

        if not (ctx.groups & ALL_READONLY_GROUPS):
            raise AuthError(403, "insufficient_scope", "User lacks readonly-admins* group")
        return ctx


def _validate_ident(value: str, field: str) -> str:
    if not IDENT_RE.match(value):
        raise ToolInputError(f"Invalid {field}: {value!r}")
    return value


def _validate_cluster(cluster: str, auth: AuthContext) -> str:
    if cluster not in SUPPORTED_CLUSTERS:
        raise ToolInputError(f"Unsupported cluster {cluster!r}; expected one of {SUPPORTED_CLUSTERS}")
    if not auth.allows_cluster(cluster):
        raise ToolInputError(
            f"Forbidden: caller {auth.user!r} lacks group 'readonly-admins-{cluster}' or 'readonly-admins'"
        )
    return cluster


def _sanitize_k8s_object(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned = {}
        for k, v in obj.items():
            if k == "metadata" and isinstance(v, dict):
                cleaned[k] = {mk: mv for mk, mv in v.items() if mk != "managedFields"}
            elif k == "items" and isinstance(v, list):
                cleaned[k] = [_sanitize_k8s_object(item) for item in v]
            else:
                cleaned[k] = v
        return cleaned
    return obj


def _summarize_item(item: dict[str, Any], default_kind: str) -> dict[str, Any]:
    meta = item.get("metadata") or {}
    status = item.get("status") or {}
    kind = item.get("kind") or default_kind
    summary: dict[str, Any] = {
        "name": meta.get("name"),
        "created": meta.get("creationTimestamp"),
    }
    if meta.get("namespace"):
        summary["namespace"] = meta["namespace"]

    conditions = status.get("conditions")
    if isinstance(conditions, list) and conditions:
        ready = next((c for c in conditions if c.get("type") == "Ready"), None)
        if ready:
            summary["ready"] = ready.get("status")
            if ready.get("reason"):
                summary["reason"] = ready.get("reason")
            if ready.get("message") and ready.get("status") != "True":
                summary["message"] = str(ready.get("message"))[:300]
        else:
            cond = conditions[0]
            summary["condition"] = cond.get("type")
            summary["status"] = cond.get("status")
            if cond.get("reason"):
                summary["reason"] = cond.get("reason")
            if cond.get("message") and cond.get("status") != "True":
                summary["message"] = str(cond.get("message"))[:300]

    if kind == "Pod":
        cs = status.get("containerStatuses") or []
        summary["phase"] = status.get("phase")
        summary["node"] = (item.get("spec") or {}).get("nodeName")
        summary["restarts"] = sum(c.get("restartCount", 0) for c in cs)
        summary["ready_containers"] = f"{sum(1 for c in cs if c.get('ready'))}/{len(cs)}"
    elif kind == "Node":
        summary["version"] = (status.get("nodeInfo") or {}).get("kubeletVersion")
    elif kind in ("Deployment", "StatefulSet"):
        summary["replicas"] = f"{status.get('readyReplicas', 0)}/{(item.get('spec') or {}).get('replicas', 0)}"
    elif kind == "DaemonSet":
        summary["ready_nodes"] = f"{status.get('numberReady', 0)}/{status.get('desiredNumberScheduled', 0)}"
    elif kind == "Job":
        summary["active"] = status.get("active", 0)
        summary["succeeded"] = status.get("succeeded", 0)
        summary["failed"] = status.get("failed", 0)
    elif kind == "Event":
        inv = item.get("involvedObject") or {}
        summary = {
            "time": item.get("lastTimestamp") or item.get("eventTime") or meta.get("creationTimestamp"),
            "namespace": meta.get("namespace"),
            "type": item.get("type"),
            "reason": item.get("reason"),
            "count": item.get("count", 1),
            "object": f"{inv.get('kind', '')}/{inv.get('name', '')}".strip("/"),
            "message": str(item.get("message") or "")[:300],
        }
    elif "phase" in status:
        summary["phase"] = status["phase"]
    elif status.get("lastAppliedRevision"):
        summary["lastAppliedRevision"] = status["lastAppliedRevision"]

    return summary


def _truncate_text(text: str, max_bytes: int = MAX_OUTPUT_BYTES) -> str:
    raw = text.encode("utf-8", errors="replace")
    if len(raw) <= max_bytes:
        return text
    clipped = raw[: max_bytes - 128].decode("utf-8", errors="ignore")
    return f"{clipped}\n...[truncated output from {len(raw)} to {max_bytes} bytes]"


class K8sClient:
    """Multi-cluster Kubernetes HTTP client supporting platform SA + tenant mTLS certs."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._ssl_cache: dict[str, tuple[tuple[int, int, int], ssl.SSLContext]] = {}
        self._discovery_cache: dict[tuple[str, str], dict[str, bool]] = {}

    def _platform_base_url(self) -> str:
        host = os.environ.get("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"https://{host}:{port}"

    def _tenant_ssl_context(self, cluster: str) -> ssl.SSLContext:
        cdir = os.path.join(self.config.cert_dir, cluster)
        ca_path = os.path.join(cdir, "ca.crt")
        crt_path = os.path.join(cdir, "tls.crt")
        key_path = os.path.join(cdir, "tls.key")
        mtimes = (
            os.stat(ca_path).st_mtime_ns,
            os.stat(crt_path).st_mtime_ns,
            os.stat(key_path).st_mtime_ns,
        )
        with self._lock:
            cached = self._ssl_cache.get(cluster)
            if cached and cached[0] == mtimes:
                return cached[1]
            ctx = ssl.create_default_context(cafile=ca_path)
            ctx.load_cert_chain(certfile=crt_path, keyfile=key_path)
            self._ssl_cache[cluster] = (mtimes, ctx)
            return ctx

    def request(self, cluster: str, path: str, accept: str = "application/json") -> tuple[int, str]:
        """Issue a strict GET request against the target cluster API."""
        headers = {"Accept": accept}
        if cluster == "platform":
            base_url = self._platform_base_url()
            token_path = "/var/run/secrets/kubernetes.io/serviceaccount/token"
            ca_path = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
            with open(token_path, encoding="utf-8") as tf:
                headers["Authorization"] = f"Bearer {tf.read().strip()}"
            ssl_ctx = ssl.create_default_context(cafile=ca_path)
        else:
            base_url = f"https://kube-{cluster}.tenant-{cluster}.svc.cluster.local:6443"
            ssl_ctx = self._tenant_ssl_context(cluster)

        req = urllib.request.Request(f"{base_url}{path}", headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, context=ssl_ctx, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            return exc.code, body
        except urllib.error.URLError as exc:
            raise ToolInputError(f"Cluster {cluster} API unreachable: {exc.reason}") from exc

    def request_http(self, url: str, accept: str = "application/json") -> tuple[int, str]:
        """Issue a strict GET request against an internal HTTP service URL."""
        req = urllib.request.Request(url, headers={"Accept": accept}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            raise ToolInputError(f"Service request to {url} failed: {exc.reason}") from exc

    def _resolve_resource(self, cluster: str, resource: str, api_version: str | None) -> tuple[str, str, bool]:
        res_clean = resource.strip().lower()
        if res_clean in FORBIDDEN_RESOURCES or "/" in res_clean:
            raise ToolInputError(f"Resource {resource!r} is forbidden by server policy")
        _validate_ident(res_clean, "resource")

        if api_version is None:
            mapped = RESOURCE_MAP.get(res_clean)
            if not mapped:
                raise ToolInputError(
                    f"Unknown/ambiguous resource {resource!r}; specify explicit api_version (e.g. postgresql.cnpg.io/v1)"
                )
            return mapped

        av_clean = api_version.strip()
        if not API_VERSION_RE.match(av_clean):
            raise ToolInputError(f"Invalid api_version: {api_version!r}")
        if res_clean in RESOURCE_MAP and RESOURCE_MAP[res_clean][0] == av_clean:
            return RESOURCE_MAP[res_clean]

        prefix = f"/api/{av_clean}" if av_clean == "v1" else f"/apis/{av_clean}"
        with self._lock:
            disc = self._discovery_cache.get((cluster, av_clean))
        if disc is None:
            code, body = self.request(cluster, prefix)
            if code != 200:
                raise ToolInputError(f"Discovery failed on {cluster} for {av_clean}: HTTP {code}")
            doc = json.loads(body)
            disc = {}
            for item in doc.get("resources") or []:
                name = item.get("name", "")
                if "/" not in name:
                    disc[name] = bool(item.get("namespaced", True))
                    for short in item.get("shortNames") or []:
                        disc[short] = bool(item.get("namespaced", True))
            with self._lock:
                self._discovery_cache[(cluster, av_clean)] = disc

        if res_clean not in disc:
            raise ToolInputError(f"Resource {res_clean!r} not found in {av_clean} on {cluster}")
        return av_clean, res_clean, disc[res_clean]

    def tool_k8s_get(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Execute k8s_get against one cluster."""
        cluster = _validate_cluster(str(args.get("cluster", "")), auth)
        resource = str(args.get("resource", ""))
        api_version = args.get("api_version")
        namespace = args.get("namespace")
        name = args.get("name")
        label_selector = args.get("label_selector")
        field_selector = args.get("field_selector")
        summary = bool(args.get("summary", True))

        av, plural, namespaced = self._resolve_resource(cluster, resource, str(api_version) if api_version else None)
        if plural in FORBIDDEN_RESOURCES:
            raise ToolInputError(f"Resource {plural!r} is forbidden by server policy")

        base = f"/api/{av}" if av == "v1" else f"/apis/{av}"
        if namespace:
            if not namespaced:
                raise ToolInputError(f"Resource {plural!r} is cluster-scoped; omit namespace")
            ns_clean = _validate_ident(str(namespace), "namespace")
            path = f"{base}/namespaces/{ns_clean}/{plural}"
        else:
            path = f"{base}/{plural}"

        if name:
            if namespaced and not namespace:
                raise ToolInputError(f"Getting named {plural!r} requires namespace")
            path = f"{path}/{_validate_ident(str(name), 'name')}"

        query: dict[str, str] = {}
        if label_selector:
            query["labelSelector"] = str(label_selector)
        if field_selector:
            query["fieldSelector"] = str(field_selector)
        if not name:
            query["limit"] = "200"
        if query:
            path = f"{path}?{urllib.parse.urlencode(query)}"

        code, body = self.request(cluster, path)
        if code != 200:
            raise ToolInputError(f"{cluster} GET {path} returned HTTP {code}: {body[:400]}")

        doc = json.loads(body)
        if summary and isinstance(doc, dict) and isinstance(doc.get("items"), list):
            default_kind = str(doc.get("kind", "")).removesuffix("List")
            out = {
                "cluster": cluster,
                "resource": plural,
                "count": len(doc["items"]),
                "items": [_summarize_item(item, default_kind) for item in doc["items"]],
            }
            return _truncate_text(json.dumps(out, indent=2))
        return _truncate_text(json.dumps(_sanitize_k8s_object(doc), indent=2))

    def tool_k8s_logs(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Execute k8s_logs for a Pod container."""
        cluster = _validate_cluster(str(args.get("cluster", "")), auth)
        ns = _validate_ident(str(args.get("namespace", "")), "namespace")
        pod = _validate_ident(str(args.get("pod", "")), "pod")
        tail_lines = max(1, min(MAX_LOG_LINES, int(args.get("tail_lines", 100))))

        query: dict[str, Any] = {"tailLines": tail_lines, "timestamps": "true"}
        if args.get("container"):
            query["container"] = _validate_ident(str(args["container"]), "container")
        if args.get("since_seconds") is not None:
            query["sinceSeconds"] = max(1, int(args["since_seconds"]))
        if args.get("previous"):
            query["previous"] = "true"

        path = f"/api/v1/namespaces/{ns}/pods/{pod}/log?{urllib.parse.urlencode(query)}"
        code, body = self.request(cluster, path, accept="text/plain, application/json")
        if code != 200:
            raise ToolInputError(f"{cluster} logs returned HTTP {code}: {body[:400]}")

        grep_term = args.get("grep")
        if grep_term:
            needle = str(grep_term)
            body = "\n".join(line for line in body.splitlines() if needle in line)
        return _truncate_text(body)

    def tool_k8s_events(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Execute k8s_events sorted newest-first."""
        cluster = _validate_cluster(str(args.get("cluster", "")), auth)
        namespace = args.get("namespace")
        involved = args.get("involved_object")
        only_warnings = bool(args.get("only_warnings", False))
        limit = max(1, min(MAX_EVENTS_LIMIT, int(args.get("limit", 50))))

        base = "/api/v1"
        path = f"{base}/namespaces/{_validate_ident(str(namespace), 'namespace')}/events" if namespace else f"{base}/events"
        selectors = []
        if only_warnings:
            selectors.append("type=Warning")
        if involved:
            selectors.append(f"involvedObject.name={_validate_ident(str(involved), 'involved_object')}")
        query: dict[str, Any] = {"limit": 300}
        if selectors:
            query["fieldSelector"] = ",".join(selectors)
        path = f"{path}?{urllib.parse.urlencode(query)}"

        code, body = self.request(cluster, path)
        if code != 200:
            raise ToolInputError(f"{cluster} events returned HTTP {code}: {body[:400]}")

        items = (json.loads(body)).get("items") or []
        items.sort(
            key=lambda e: str(
                e.get("lastTimestamp")
                or e.get("eventTime")
                or (e.get("metadata") or {}).get("creationTimestamp")
                or ""
            ),
            reverse=True,
        )
        out = {
            "cluster": cluster,
            "count": min(len(items), limit),
            "events": [_summarize_item(item, "Event") for item in items[:limit]],
        }
        return _truncate_text(json.dumps(out, indent=2))

    def tool_flux_status(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Summarize GitRepository, Kustomization, and HelmRelease health across platform/internal."""
        target = str(args.get("cluster", "all"))
        only_unready = bool(args.get("only_unready", False))
        if target not in ("all", "platform", "internal"):
            raise ToolInputError("flux_status cluster must be 'all', 'platform', or 'internal'")

        flux_targets = []
        if target in ("all", "platform") and auth.allows_cluster("platform"):
            flux_targets.append(("platform", ("flux-system",)))
        if target in ("all", "internal") and auth.allows_cluster("internal"):
            flux_targets.append(("internal", ("flux-system", "flux-dmz", "flux-oci")))
        if not flux_targets:
            raise ToolInputError(f"Forbidden: caller {auth.user!r} lacks Flux cluster access for {target!r}")

        resources = (
            ("GitRepository", "/apis/source.toolkit.fluxcd.io/v1", "gitrepositories"),
            ("Kustomization", "/apis/kustomize.toolkit.fluxcd.io/v1", "kustomizations"),
            ("HelmRelease", "/apis/helm.toolkit.fluxcd.io/v2", "helmreleases"),
        )
        results: list[dict[str, Any]] = []
        for cluster, namespaces in flux_targets:
            for ns in namespaces:
                for kind, base, plural in resources:
                    code, body = self.request(cluster, f"{base}/namespaces/{ns}/{plural}")
                    if code == 404:
                        continue
                    if code != 200:
                        raise ToolInputError(f"{cluster}/{ns}/{plural} returned HTTP {code}: {body[:300]}")
                    for item in (json.loads(body)).get("items") or []:
                        summary = _summarize_item(item, kind)
                        if only_unready and summary.get("ready") == "True":
                            continue
                        summary["cluster"] = cluster
                        summary["kind"] = kind
                        if (item.get("spec") or {}).get("suspend"):
                            summary["suspended"] = True
                        results.append(summary)

        return _truncate_text(json.dumps({"count": len(results), "resources": results}, indent=2))

    def tool_vm_query(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Execute a read-only PromQL/MetricsQL query against VictoriaMetrics."""
        cluster = _validate_cluster(str(args.get("cluster", "")), auth)
        query = str(args.get("query", "")).strip()
        if not query:
            raise ToolInputError("vm_query requires a non-empty PromQL/MetricsQL 'query'")

        start = args.get("start")
        end = args.get("end")
        time_arg = args.get("time")
        step = args.get("step")
        if (start is not None) != (end is not None):
            raise ToolInputError("vm_query range query requires both 'start' and 'end'")

        if start is not None and end is not None:
            endpoint = "/api/v1/query_range"
            params: dict[str, str] = {
                "query": query,
                "start": str(start),
                "end": str(end),
                "step": str(step or "60s"),
            }
        else:
            endpoint = "/api/v1/query"
            params = {"query": query}
            if time_arg is not None:
                params["time"] = str(time_arg)

        qs = urllib.parse.urlencode(params)
        if cluster == "platform":
            code, body = self.request_http(f"{self.config.platform_vm_url.rstrip('/')}{endpoint}?{qs}")
        else:
            svc = {
                "internal": "vmauth-vm-query",
                "dmz": "vmauth-dmz-query",
                "oci": "vmauth-oci-query",
            }[cluster]
            code, body = self.request(
                "internal",
                f"/api/v1/namespaces/monitoring/services/http:{svc}:8427/proxy{endpoint}?{qs}",
            )

        if code != 200:
            raise ToolInputError(f"{cluster} vm_query returned HTTP {code}: {body[:400]}")
        try:
            doc = json.loads(body)
        except Exception as exc:
            raise ToolInputError(f"{cluster} vm_query returned invalid JSON: {body[:200]}") from exc
        return _truncate_text(json.dumps(doc, indent=2))

    @staticmethod
    def _summarize_alert(alert: dict[str, Any], source: str) -> dict[str, Any]:
        labels = alert.get("labels") or {}
        ann = alert.get("annotations") or {}
        st_obj = alert.get("status") or {}
        return {
            "source": source,
            "cluster": labels.get("cluster") or ("kube-platform" if source == "platform" else "kube-internal"),
            "alertname": labels.get("alertname"),
            "severity": labels.get("severity"),
            "state": st_obj.get("state"),
            "startsAt": alert.get("startsAt"),
            "labels": labels,
            "annotations": {k: ann[k] for k in ("summary", "description") if k in ann},
        }

    def tool_alertmanager_alerts(self, args: dict[str, Any], auth: AuthContext) -> str:
        """Fetch read-only alerts from platform and/or internal Alertmanagers scoped by RBAC."""
        target = str(args.get("cluster", "all"))
        if target not in ("all", *SUPPORTED_CLUSTERS):
            raise ToolInputError("alertmanager_alerts cluster must be 'all', 'platform', 'internal', 'dmz', or 'oci'")

        want_platform = (target in ("all", "platform")) and auth.allows_cluster("platform")
        allowed_tenants = [c for c in ("internal", "dmz", "oci") if target in ("all", c) and auth.allows_cluster(c)]
        if not (want_platform or allowed_tenants):
            raise ToolInputError(f"Forbidden: caller {auth.user!r} lacks Alertmanager cluster access for {target!r}")

        query_items: list[tuple[str, str]] = [
            ("active", "true" if bool(args.get("active_only", True)) else "false"),
            ("silenced", "true" if bool(args.get("silenced", False)) else "false"),
            ("inhibited", "true" if bool(args.get("inhibited", False)) else "false"),
        ]
        raw_filters = args.get("filter") or []
        if isinstance(raw_filters, str):
            raw_filters = [raw_filters]
        for item in raw_filters:
            if isinstance(item, str) and item.strip():
                query_items.append(("filter", item.strip()))
        qs = urllib.parse.urlencode(query_items, doseq=True)

        alerts_out: list[dict[str, Any]] = []
        if want_platform:
            code, body = self.request_http(f"{self.config.platform_alertmanager_url.rstrip('/')}/api/v2/alerts?{qs}")
            if code != 200:
                raise ToolInputError(f"platform Alertmanager returned HTTP {code}: {body[:400]}")
            for alert in json.loads(body) or []:
                if isinstance(alert, dict):
                    alerts_out.append(self._summarize_alert(alert, "platform"))

        if allowed_tenants:
            code, body = self.request(
                "internal",
                f"/api/v1/namespaces/monitoring/services/http:vmalertmanager-vm:9093/proxy/api/v2/alerts?{qs}",
            )
            if code != 200:
                raise ToolInputError(f"internal Alertmanager returned HTTP {code}: {body[:400]}")
            allowed_labels = {f"kube-{c}" for c in allowed_tenants}
            for alert in json.loads(body) or []:
                if not isinstance(alert, dict):
                    continue
                cluster_lbl = str((alert.get("labels") or {}).get("cluster") or "")
                if cluster_lbl in allowed_labels or (not cluster_lbl and "internal" in allowed_tenants):
                    alerts_out.append(self._summarize_alert(alert, "internal"))

        return _truncate_text(json.dumps({"count": len(alerts_out), "alerts": alerts_out}, indent=2))


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "k8s_get",
        "description": "Read or list non-secret Kubernetes resources on platform, internal, dmz, or oci. Secrets are always blocked.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": list(SUPPORTED_CLUSTERS)},
                "resource": {"type": "string", "description": "Plural or short resource name (e.g. pods, nodes, tracingpolicies)."},
                "api_version": {"type": "string", "description": "Optional explicit apiVersion (e.g. postgresql.cnpg.io/v1) for ambiguous/custom CRDs."},
                "namespace": {"type": "string"},
                "name": {"type": "string"},
                "label_selector": {"type": "string"},
                "field_selector": {"type": "string"},
                "summary": {"type": "boolean", "default": True, "description": "True returns compact status summaries; false returns sanitized JSON."},
            },
            "required": ["cluster", "resource"],
        },
    },
    {
        "name": "k8s_logs",
        "description": "Fetch read-only Pod logs from platform, internal, dmz, or oci (max 500 lines).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": list(SUPPORTED_CLUSTERS)},
                "namespace": {"type": "string"},
                "pod": {"type": "string"},
                "container": {"type": "string"},
                "tail_lines": {"type": "integer", "minimum": 1, "maximum": MAX_LOG_LINES, "default": 100},
                "since_seconds": {"type": "integer", "minimum": 1},
                "previous": {"type": "boolean", "default": False},
                "grep": {"type": "string", "description": "Optional substring filter applied to returned log lines."},
            },
            "required": ["cluster", "namespace", "pod"],
        },
    },
    {
        "name": "k8s_events",
        "description": "List recent Kubernetes Events on platform, internal, dmz, or oci sorted newest-first.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": list(SUPPORTED_CLUSTERS)},
                "namespace": {"type": "string"},
                "involved_object": {"type": "string"},
                "only_warnings": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_EVENTS_LIMIT, "default": 50},
            },
            "required": ["cluster"],
        },
    },
    {
        "name": "flux_status",
        "description": "Inspect Flux GitRepository, Kustomization, and HelmRelease readiness on platform and internal (including flux-dmz and flux-oci).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": ["all", "platform", "internal"], "default": "all"},
                "only_unready": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "vm_query",
        "description": "Execute a read-only PromQL/MetricsQL instant or range query against VictoriaMetrics for platform, internal, dmz, or oci.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": list(SUPPORTED_CLUSTERS)},
                "query": {"type": "string", "description": "PromQL/MetricsQL expression."},
                "time": {"type": "string", "description": "Optional RFC3339 or Unix timestamp for instant query."},
                "start": {"type": "string", "description": "Range query start timestamp (RFC3339 or Unix); requires end."},
                "end": {"type": "string", "description": "Range query end timestamp (RFC3339 or Unix); requires start."},
                "step": {"type": "string", "default": "60s", "description": "Range query step duration (default 60s)."},
            },
            "required": ["cluster", "query"],
        },
    },
    {
        "name": "alertmanager_alerts",
        "description": "Inspect active/silenced/inhibited Alertmanager alerts scoped to caller RBAC across platform, internal, dmz, and oci.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "enum": ["all", *SUPPORTED_CLUSTERS], "default": "all"},
                "active_only": {"type": "boolean", "default": True},
                "silenced": {"type": "boolean", "default": False},
                "inhibited": {"type": "boolean", "default": False},
                "filter": {"type": "array", "items": {"type": "string"}, "description": "Optional Alertmanager label matchers."},
            },
        },
    },
]


class McpDispatcher:
    """Routes MCP JSON-RPC 2.0 requests to K8sClient tools."""

    def __init__(self, k8s: K8sClient) -> None:
        self.k8s = k8s

    def handle(self, req: dict[str, Any], auth: AuthContext) -> dict[str, Any] | None:
        """Process one JSON-RPC message; return None for notifications without an id."""
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or "method" not in req:
            return {"jsonrpc": "2.0", "id": req.get("id") if isinstance(req, dict) else None, "error": {"code": -32600, "message": "Invalid Request"}}

        req_id = req.get("id")
        method = str(req["method"])
        params = req.get("params") or {}

        if req_id is None:
            return None

        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or "2025-03-26")
            proto = client_proto if client_proto in SUPPORTED_MCP_PROTOCOLS else "2025-03-26"
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "homelab-ro", "version": "1.0.0"},
                    "instructions": "Read-only multi-cluster Kubernetes inspector across platform, internal, dmz, and oci.",
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}

        if method == "tools/call":
            return self._call_tool(req_id, params, auth)

        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def _call_tool(self, req_id: Any, params: dict[str, Any], auth: AuthContext) -> dict[str, Any]:
        tool_name = str(params.get("name", ""))
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "arguments must be an object"}}

        started = time.monotonic()
        cluster = str(args.get("cluster", ""))
        handlers = {
            "k8s_get": self.k8s.tool_k8s_get,
            "k8s_logs": self.k8s.tool_k8s_logs,
            "k8s_events": self.k8s.tool_k8s_events,
            "flux_status": self.k8s.tool_flux_status,
            "vm_query": self.k8s.tool_vm_query,
            "alertmanager_alerts": self.k8s.tool_alertmanager_alerts,
        }
        fn = handlers.get(tool_name)
        if fn is None:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"}}

        try:
            text = fn(args, auth)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            audit_log({"user": auth.user, "groups": sorted(auth.groups), "tool": tool_name, "cluster": cluster, "status": "ok", "duration_ms": elapsed_ms})
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}], "isError": False}}
        except ToolInputError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            audit_log({"user": auth.user, "groups": sorted(auth.groups), "tool": tool_name, "cluster": cluster, "status": "error", "detail": str(exc)[:200], "duration_ms": elapsed_ms})
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True}}


class McpHttpHandler(BaseHTTPRequestHandler):
    """HTTP handler serving /healthz, RFC 9728 OAuth metadata, and Streamable HTTP /mcp."""

    config: ServerConfig
    auth: AuthValidator
    dispatcher: McpDispatcher

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep stdout strictly structured JSON audit logs.

    def _send_json(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_auth_error(self, err: AuthError) -> None:
        headers: dict[str, str] = {}
        if err.status in (401, 403):
            parts = [
                'Bearer realm="homelab-mcp"',
                f'resource_metadata="{self.config.protected_resource_metadata_url}"',
                'scope="openid profile email groups"',
            ]
            if err.code:
                parts.append(f'error="{err.code}"')
            headers["WWW-Authenticate"] = ", ".join(parts)
        audit_log({"user": "-", "tool": "-", "cluster": "-", "status": f"auth_{err.status}", "detail": err.message})
        self._send_json(err.status, {"error": err.code or "unauthorized", "error_description": err.message}, headers)

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path == "/healthz":
            raw = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            self._send_json(
                200,
                {
                    "resource": self.config.public_url,
                    "authorization_servers": [self.config.issuer],
                    "bearer_methods_supported": ["header"],
                    "scopes_supported": ["openid", "profile", "email", "groups"],
                },
            )
            return

        if path == "/mcp":
            try:
                self.auth.validate_bearer(self.headers.get("Authorization"))
            except AuthError as exc:
                self._send_auth_error(exc)
                return
            self.send_error(405, "SSE stream GET /mcp not used; send JSON-RPC POST /mcp")
            return

        self.send_error(404)

    def do_DELETE(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path == "/mcp":
            try:
                self.auth.validate_bearer(self.headers.get("Authorization"))
            except AuthError as exc:
                self._send_auth_error(exc)
                return
            self.send_error(405, "Stateless Streamable HTTP server does not manage sessions")
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path != "/mcp":
            self.send_error(404)
            return

        try:
            ctx = self.auth.validate_bearer(self.headers.get("Authorization"))
        except AuthError as exc:
            self._send_auth_error(exc)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "invalid_request"})
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send_json(413 if length > MAX_BODY_BYTES else 400, {"error": "invalid_content_length"})
            return

        try:
            req = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return

        resp = self.dispatcher.handle(req, ctx)
        if resp is None:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_json(200, resp)


def create_http_server(config: ServerConfig, k8s: K8sClient | None = None, auth: AuthValidator | None = None) -> ThreadingHTTPServer:
    """Instantiate HTTP server bound to config listen_host/listen_port."""
    k8s_client = k8s or K8sClient(config)
    auth_validator = auth or AuthValidator(config)
    dispatcher = McpDispatcher(k8s_client)

    class BoundHandler(McpHttpHandler):
        pass

    BoundHandler.config = config
    BoundHandler.auth = auth_validator
    BoundHandler.dispatcher = dispatcher

    family = socket.AF_INET6 if ":" in config.listen_host else socket.AF_INET

    class DualHTTPServer(ThreadingHTTPServer):
        address_family = family
        allow_reuse_address = True

    return DualHTTPServer((config.listen_host, config.listen_port), BoundHandler)


def run_stdio(config: ServerConfig) -> int:
    """Optional local --stdio MCP loop using explicit MCP_STDIO_GROUPS."""
    groups = frozenset(config.stdio_groups)
    auth = AuthContext(user="local-stdio", groups=groups, exp=int(time.time()) + 3600)
    dispatcher = McpDispatcher(K8sClient(config))
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        req = json.loads(raw)
        resp = dispatcher.handle(req, auth)
        if resp is not None:
            print(json.dumps(resp, separators=(",", ":")), flush=True)
    return 0


def main() -> int:
    """Start homelab-mcp in Streamable HTTP mode or optional --stdio mode."""
    config = ServerConfig.from_env()
    if "--stdio" in sys.argv[1:]:
        return run_stdio(config)
    srv = create_http_server(config)
    print(f"homelab-mcp listening on [{config.listen_host}]:{config.listen_port}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
