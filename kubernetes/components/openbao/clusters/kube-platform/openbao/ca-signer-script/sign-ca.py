#!/usr/bin/env python3
"""Issue and renew an OpenBao pathlen:0/1 intermediate CA from an upstream OpenBao PKI mount."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.request


@dataclass(frozen=True)
class Config:
    """Runtime settings loaded from environment variables."""

    cluster_name: str
    cluster_domain: str
    extra_permitted_domains: tuple[str, ...]
    internal_addr: str
    internal_openbao_namespace: str
    external_addr: str
    external_auth_method: str
    external_auth_role: str
    internal_pki_mount: str
    external_pki_mount: str
    kubernetes_auth_role: str
    public_pki_base_url: str
    ca_ttl: str
    crl_expiry: str
    renew_before_seconds: int
    key_type: str
    key_bits: int
    country: str
    province: str
    locality: str
    organization: str
    ou: str
    ca_common_name: str
    max_path_length: str
    sa_token_path: Path
    internal_cacert_path: Path
    external_cacert_path: Path | None
    approle_dir: Path | None
    ready_attempts: int
    ready_interval_seconds: int

    @classmethod
    def from_env(cls) -> Config:
        """Build configuration from environment variables."""
        extra = tuple(d.strip() for d in os.environ["EXTRA_PERMITTED_DOMAINS"].split(",") if d.strip())
        cluster_name = os.environ["CLUSTER_NAME"]
        external_auth_method = os.environ.get("EXTERNAL_AUTH_METHOD", "approle").strip().lower() or "approle"
        if external_auth_method not in {"approle", "kubernetes"}:
            raise RuntimeError(f"Unsupported EXTERNAL_AUTH_METHOD: {external_auth_method}")

        external_auth_role = os.environ.get("EXTERNAL_AUTH_ROLE", "").strip()
        if external_auth_method == "kubernetes" and not external_auth_role:
            raise RuntimeError("EXTERNAL_AUTH_ROLE must be set when EXTERNAL_AUTH_METHOD=kubernetes.")

        approle_raw = os.environ.get("APPROLE_DIR", "").strip()
        if external_auth_method == "approle" and not approle_raw:
            raise RuntimeError("APPROLE_DIR must be set when EXTERNAL_AUTH_METHOD=approle.")

        external_cacert_raw = os.environ.get("EXTERNAL_CACERT_PATH", "").strip()
        return cls(
            cluster_name=cluster_name,
            cluster_domain=os.environ["CLUSTER_DOMAIN"],
            extra_permitted_domains=extra,
            internal_addr=os.environ["INTERNAL_OPENBAO_ADDR"],
            internal_openbao_namespace=os.environ.get("INTERNAL_OPENBAO_NAMESPACE", "").strip(),
            external_addr=os.environ["EXTERNAL_OPENBAO_ADDR"],
            external_auth_method=external_auth_method,
            external_auth_role=external_auth_role,
            internal_pki_mount=os.environ["INTERNAL_PKI_MOUNT"].strip("/"),
            external_pki_mount=os.environ["EXTERNAL_PKI_MOUNT"].strip("/"),
            kubernetes_auth_role=os.environ["KUBERNETES_AUTH_ROLE"],
            public_pki_base_url=os.environ.get("PUBLIC_PKI_BASE_URL", "").strip().rstrip("/"),
            ca_ttl=os.environ["CA_TTL"],
            crl_expiry=os.environ["CRL_EXPIRY"],
            renew_before_seconds=int(os.environ["RENEW_BEFORE_SECONDS"]),
            key_type=os.environ["CA_KEY_TYPE"],
            key_bits=int(os.environ["CA_KEY_BITS"]),
            country=os.environ["CA_COUNTRY"],
            province=os.environ["CA_PROVINCE"],
            locality=os.environ["CA_LOCALITY"],
            organization=os.environ["CA_ORGANIZATION"],
            ou=os.environ["CA_OU"],
            ca_common_name=os.environ.get("CA_COMMON_NAME", "").strip() or f"{cluster_name} Workload Intermediate CA",
            max_path_length=os.environ.get("MAX_PATH_LENGTH", "0").strip() or "0",
            sa_token_path=Path(os.environ["SA_TOKEN_PATH"]),
            internal_cacert_path=Path(os.environ["INTERNAL_CACERT_PATH"]),
            external_cacert_path=Path(external_cacert_raw) if external_cacert_raw else None,
            approle_dir=Path(approle_raw) if approle_raw else None,
            ready_attempts=int(os.environ["READY_ATTEMPTS"]),
            ready_interval_seconds=int(os.environ["READY_INTERVAL_SECONDS"]),
        )

    @property
    def common_name(self) -> str:
        """Return the intermediate CA Common Name."""
        return self.ca_common_name

    @property
    def permitted_dns_domains(self) -> str:
        """Return comma-separated X.509 Name Constraints DNS domains for this cluster."""
        return ",".join((self.cluster_domain, *self.extra_permitted_domains))

    def subject_payload(self) -> dict[str, str]:
        """Return X.509 subject attributes shared across CSR generation and signing."""
        return {
            "common_name": self.common_name,
            "country": self.country,
            "province": self.province,
            "locality": self.locality,
            "organization": self.organization,
            "ou": self.ou,
        }


class OpenBaoClient:
    """Minimal HTTPS JSON client for OpenBao with automatic token revocation."""

    def __init__(self, base_url: str, *, cafile: Path | None = None, namespace: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.ctx = ssl.create_default_context(cafile=str(cafile)) if cafile else ssl.create_default_context()
        clean_ns = namespace.strip("/") if namespace else ""
        self.namespace = clean_ns or None
        self.token: str | None = None

    def __enter__(self) -> OpenBaoClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.revoke()

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        use_namespace: bool = True,
    ) -> dict:
        """Send an HTTPS JSON request to OpenBao and return the decoded response."""
        headers = {"Accept": "application/json"}
        if use_namespace and self.namespace:
            headers["X-Vault-Namespace"] = self.namespace
        data: bytes | None = None
        if self.token:
            headers["X-Vault-Token"] = self.token
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        url = f"{self.base_url}/{path.lstrip('/')}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30, context=self.ctx) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"OpenBao {method} {path} failed ({exc.code}): {body}") from exc

    def get(self, path: str, *, use_namespace: bool = True) -> dict:
        """Send an HTTP GET request to OpenBao."""
        return self.request("GET", path, use_namespace=use_namespace)

    def post(self, path: str, payload: dict | None = None, *, use_namespace: bool = True) -> dict:
        """Send an HTTP POST request to OpenBao."""
        return self.request("POST", path, payload, use_namespace=use_namespace)

    def login_kubernetes(self, role: str, jwt: str) -> None:
        """Authenticate using root-namespace Kubernetes auth and store the client token."""
        resp = self.post("/v1/auth/kubernetes/login", {"role": role, "jwt": jwt}, use_namespace=False)
        self.token = (resp.get("auth") or {}).get("client_token") or None
        if not self.token:
            raise RuntimeError("OpenBao Kubernetes login did not return a client token.")

    def login_approle(self, role_id: str, secret_id: str) -> None:
        """Authenticate using AppRole and store the client token."""
        resp = self.post("/v1/auth/approle/login", {"role_id": role_id, "secret_id": secret_id}, use_namespace=False)
        self.token = (resp.get("auth") or {}).get("client_token") or None
        if not self.token:
            raise RuntimeError("External OpenBao AppRole login did not return a client token.")

    def revoke(self) -> None:
        """Best-effort self-revocation of the current client token."""
        if not self.token:
            return
        try:
            self.post("/v1/auth/token/revoke-self", use_namespace=False)
        except Exception:
            pass
        finally:
            self.token = None


def connect_internal(cfg: Config) -> OpenBaoClient:
    """Wait until vault-config-operator configures the internal PKI mount and auth role."""
    client = OpenBaoClient(
        cfg.internal_addr,
        cafile=cfg.internal_cacert_path,
        namespace=cfg.internal_openbao_namespace or None,
    )
    for attempt in range(1, cfg.ready_attempts + 1):
        try:
            jwt = cfg.sa_token_path.read_text(encoding="utf-8").strip()
            client.login_kubernetes(cfg.kubernetes_auth_role, jwt)
            client.get(f"/v1/{cfg.internal_pki_mount}/config/issuers")
            return client
        except Exception as exc:
            client.revoke()
            print(
                f"Waiting for target OpenBao {cfg.internal_pki_mount}/ "
                f"and {cfg.kubernetes_auth_role} (attempt {attempt}/{cfg.ready_attempts}): {exc}",
                flush=True,
            )
            if attempt < cfg.ready_attempts:
                time.sleep(cfg.ready_interval_seconds)
    raise RuntimeError("Timed out waiting for target OpenBao readiness.")


def fetch_parent_ca_pem(cfg: Config) -> str:
    """Fetch the active parent CA certificate PEM from the upstream OpenBao PKI mount."""
    url = f"{cfg.external_addr.rstrip('/')}/v1/{cfg.external_pki_mount}/ca/pem"
    req = urllib.request.Request(url, headers={"Accept": "application/x-pem-file"}, method="GET")
    ctx = ssl.create_default_context(cafile=str(cfg.external_cacert_path)) if cfg.external_cacert_path else None
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        return resp.read().decode("utf-8").strip()


def ca_needs_renewal(internal: OpenBaoClient, cfg: Config) -> bool:
    """Return True unless the default issuer exists, matches parent CA, and has sufficient lifetime."""
    try:
        resp = internal.get(f"/v1/{cfg.internal_pki_mount}/issuer/default")
    except RuntimeError:
        return True

    data = resp.get("data") or {}
    issuer_name = data.get("issuer_name") or ""
    if not issuer_name.startswith("exp-"):
        return True
    try:
        exp_epoch = int(issuer_name.removeprefix("exp-"))
    except ValueError:
        return True

    remaining = exp_epoch - int(time.time())
    if remaining < cfg.renew_before_seconds:
        print(
            f"Existing default issuer {issuer_name} has {remaining // 86400} days remaining; rotating CA.",
            flush=True,
        )
        return True

    chain_pems = {cert.strip() for cert in (data.get("ca_chain") or []) if isinstance(cert, str) and cert.strip()}
    parent_pem = fetch_parent_ca_pem(cfg)
    if parent_pem and parent_pem not in chain_pems:
        print(
            f"Issuer {issuer_name} chain does not include current {cfg.external_pki_mount} CA; rotating CA.",
            flush=True,
        )
        return True

    print(
        f"Existing default issuer {issuer_name} valid for {remaining // 86400} more days; skipping re-sign.",
        flush=True,
    )
    return False


def rotate_intermediate_ca(internal: OpenBaoClient, cfg: Config) -> None:
    """Generate an internal CSR, sign it via the upstream OpenBao PKI mount, and activate the new issuer."""
    print("Generating internal intermediate CSR inside target OpenBao...", flush=True)
    gen = internal.post(
        f"/v1/{cfg.internal_pki_mount}/intermediate/generate/internal",
        {"key_type": cfg.key_type, "key_bits": cfg.key_bits, **cfg.subject_payload()},
    )
    gen_data = gen.get("data") or {}
    key_id = gen_data.get("key_id") or ""
    csr = gen_data.get("csr") or ""
    if not key_id or "BEGIN CERTIFICATE REQUEST" not in csr:
        raise RuntimeError(f"Invalid key_id or CSR returned from {cfg.internal_pki_mount}/intermediate/generate/internal.")

    print("Authenticating to upstream OpenBao to sign intermediate CSR...", flush=True)
    with OpenBaoClient(cfg.external_addr, cafile=cfg.external_cacert_path) as external:
        if cfg.external_auth_method == "kubernetes":
            jwt = cfg.sa_token_path.read_text(encoding="utf-8").strip()
            external.login_kubernetes(cfg.external_auth_role, jwt)
        else:
            assert cfg.approle_dir is not None
            external.login_approle(
                (cfg.approle_dir / "role_id").read_text(encoding="utf-8").strip(),
                (cfg.approle_dir / "secret_id").read_text(encoding="utf-8").strip(),
            )
        sign = external.post(
            f"/v1/{cfg.external_pki_mount}/root/sign-intermediate",
            {
                "csr": csr,
                "format": "pem",
                "ttl": cfg.ca_ttl,
                "max_path_length": cfg.max_path_length,
                "permitted_dns_domains": cfg.permitted_dns_domains,
                "use_csr_values": "false",
                **cfg.subject_payload(),
            },
        )
        sign_data = sign.get("data") or {}
        signed_pem = (sign_data.get("certificate") or "").strip()
        expiration = int(sign_data["expiration"])

        chain_resp = external.get(f"/v1/{cfg.external_pki_mount}/cert/ca_chain")
        parent_chain = ((chain_resp.get("data") or {}).get("certificate") or "").strip()

    if "BEGIN CERTIFICATE" not in signed_pem or "BEGIN CERTIFICATE" not in parent_chain:
        raise RuntimeError("Signed certificate or parent CA chain from upstream OpenBao is empty.")

    print("Importing signed intermediate certificate bundle into target OpenBao...", flush=True)
    imported = internal.post(
        f"/v1/{cfg.internal_pki_mount}/intermediate/set-signed",
        {"certificate": f"{signed_pem}\n{parent_chain}\n"},
    )
    mapping = (imported.get("data") or {}).get("mapping") or {}
    new_issuer_id = next((issuer for issuer, mapped in mapping.items() if mapped == key_id), "")
    if not new_issuer_id:
        raise RuntimeError(f"Could not resolve imported issuer ID for key_id {key_id}.")

    internal.post(f"/v1/{cfg.internal_pki_mount}/issuer/{new_issuer_id}", {"issuer_name": f"exp-{expiration}"})
    internal.post(f"/v1/{cfg.internal_pki_mount}/config/issuers", {"default": new_issuer_id})
    print(f"Set default issuer {new_issuer_id} (exp-{expiration}).", flush=True)


def configure_pki_metadata(internal: OpenBaoClient, cfg: Config) -> None:
    """Configure AIA issuing URLs and CRL settings on the target PKI mount."""
    mount_url = cfg.public_pki_base_url or f"{cfg.internal_addr.rstrip('/')}/v1/{cfg.internal_pki_mount}"
    internal.post(
        f"/v1/{cfg.internal_pki_mount}/config/urls",
        {
            "issuing_certificates": [f"{mount_url}/ca"],
            "crl_distribution_points": [f"{mount_url}/crl"],
        },
    )
    internal.post(
        f"/v1/{cfg.internal_pki_mount}/config/crl",
        {"expiry": cfg.crl_expiry, "auto_rebuild": True, "ocsp_disable": True},
    )
    print(f"Configured OpenBao {cfg.internal_pki_mount}/ URLs and CRL.", flush=True)


def main() -> int:
    """Ensure the target PKI mount holds a valid Name-Constrained intermediate CA."""
    cfg = Config.from_env()
    with connect_internal(cfg) as internal:
        if ca_needs_renewal(internal, cfg):
            rotate_intermediate_ca(internal, cfg)
        configure_pki_metadata(internal, cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
