#!/usr/bin/env python3
"""Initialize Jellyfin IPv6/proxy config and Harbor-verified K0lin/jellyfin-plugin-sso."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import ssl
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

CA_BUNDLE = Path("/etc/ssl/custom/ca-certificates.crt")
NETWORK_XML = Path("/config/config/network.xml")
ENCODING_XML = Path("/config/config/encoding.xml")
BRANDING_XML = Path("/config/config/branding.xml")
JELLYFIN_DB = Path("/config/data/jellyfin.db")
PLUGINS_DIR = Path("/config/plugins")
PLUGIN_VERSION = "5.1.1"
PLUGIN_DIR = PLUGINS_DIR / "SSO-Auth_5.1.1.0"
PLUGIN_STAMP = PLUGIN_DIR / ".sha256"
EXPECTED_SHA256 = "db126b4763bda3a3754fa2103232fc03ef1bf929cfeda35f2e9af39c875233b1"
HARBOR_HOST = "https://harbor.platform.kube.internal.jackie.gg"
HARBOR_REPO = "charts/jellyfin-plugin-sso"

SSO_CONFIG_XML = PLUGINS_DIR / "configurations" / "SSO-Auth.xml"
PUBLIC_SECRET_PATH = Path("/run/secrets/jellyfin-oidc/public_client_secret")
INTERNAL_SECRET_PATH = Path("/run/secrets/jellyfin-oidc/internal_client_secret")
JELLYFIN_API_KEY_PATH = Path("/run/secrets/jellyfin-api/api_key")
MANAGED_API_KEY_NAME = "homelab-media-sync"

XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XSD_NS = "http://www.w3.org/2001/XMLSchema"
KNOWN_PROXIES = ("fd00::/8", "fd0d:5283:9200::/48")
HW_DECODING_CODECS = ("h264", "vc1", "hevc", "mpeg2video", "vp8", "vp9")
ENCODING_SETTINGS = (
    ("HardwareAccelerationType", "qsv"),
    ("VaapiDevice", "/dev/dri/renderD128"),
    ("QsvDevice", "/dev/dri/renderD128"),
    ("PreferSystemNativeHwDecoder", "true"),
    ("EnableDecodingColorDepth10Hevc", "true"),
    ("EnableDecodingColorDepth10Vp9", "true"),
    ("EnableTonemapping", "true"),
    ("EnableVppTonemapping", "false"),
    ("EnableHardwareEncoding", "true"),
    ("AllowHevcEncoding", "true"),
    ("AllowAv1Encoding", "false"),
    ("EnableIntelLowPowerH264HwEncoder", "false"),
    ("EnableIntelLowPowerHevcHwEncoder", "false"),
    ("EnableThrottling", "true"),
    ("EnableSegmentDeletion", "true"),
    ("EnableSubtitleExtraction", "false"),
)
LOGIN_DISCLAIMER = (
    '<form action="/sso/login">'
    '<button class="raised block emby-button button-submit">'
    "Sign in with Authentik"
    "</button>"
    "</form>"
    '<p class="sso-mobile-hint">'
    "Mobile &amp; TV apps: tap Use Quick Connect and approve the code in your browser."
    "</p>"
)
CUSTOM_CSS = (
    ".disclaimerContainer {\n"
    "  display: block;\n"
    "}\n"
    ".sso-mobile-hint {\n"
    "  margin-top: 0.75em;\n"
    "  font-size: 0.85em;\n"
    "  opacity: 0.8;\n"
    "}\n"
)


def atomic_write_bytes(path: Path, data: bytes, mode: int) -> None:
    """Atomically write bytes with explicit permissions and fsync."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


def set_text_child(parent: ET.Element, tag: str, value: str) -> ET.Element:
    """Find or create a child element and set its text."""
    child = parent.find(tag)
    if child is None:
        child = ET.SubElement(parent, tag)
    child.text = value
    return child


def ensure_network_xml() -> None:
    """Ensure Jellyfin binds IPv6 and trusts internal Envoy/Gateway proxies."""
    ET.register_namespace("xsi", XSI_NS)
    ET.register_namespace("xsd", XSD_NS)
    NETWORK_XML.parent.mkdir(parents=True, exist_ok=True)
    if NETWORK_XML.exists():
        tree = ET.parse(NETWORK_XML)
        root = tree.getroot()
    else:
        root = ET.Element("NetworkConfiguration", {f"xmlns:xsi": XSI_NS, f"xmlns:xsd": XSD_NS})
        set_text_child(root, "EnableIPv4", "true")
        set_text_child(root, "EnableRemoteAccess", "true")
        set_text_child(root, "EnableHttps", "false")
        set_text_child(root, "RequireHttps", "false")
        tree = ET.ElementTree(root)

    stale_ipv6 = root.find("EnableIPV6")
    if stale_ipv6 is not None:
        root.remove(stale_ipv6)
    set_text_child(root, "EnableIPv6", "true")
    kp = root.find("KnownProxies")
    if kp is None:
        kp = ET.SubElement(root, "KnownProxies")
    existing = {el.text.strip() for el in kp.findall("string") if el.text}
    for cidr in KNOWN_PROXIES:
        if cidr not in existing:
            item = ET.SubElement(kp, "string")
            item.text = cidr

    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    atomic_write_bytes(NETWORK_XML, buf.getvalue() + b"\n", 0o644)
    print(f"Configured IPv6 and KnownProxies in {NETWORK_XML}.")


def http_get_bytes(url: str, ctx: ssl.SSLContext, headers: dict[str, str] | None = None) -> bytes:
    """Perform an HTTPS GET using the trusted homelab+system CA bundle."""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, context=ctx, timeout=30) as resp:
        return resp.read()


def ensure_plugin_binary(ctx: ssl.SSLContext) -> None:
    """Download, verify SHA-256, and install the SSO-Auth plugin from Harbor OCI."""
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    if PLUGIN_STAMP.is_file() and (PLUGIN_DIR / "SSO-Auth.dll").is_file():
        if PLUGIN_STAMP.read_text(encoding="utf-8").strip() == EXPECTED_SHA256:
            print(f"Verified cached SSO-Auth {PLUGIN_VERSION} plugin at {PLUGIN_DIR}.")
            return

    token_url = f"{HARBOR_HOST}/service/token?service=harbor-registry&scope=repository:{HARBOR_REPO}:pull"
    token = json.loads(http_get_bytes(token_url, ctx))["token"]

    manifest_url = f"{HARBOR_HOST}/v2/{HARBOR_REPO}/manifests/v{PLUGIN_VERSION}"
    manifest = json.loads(
        http_get_bytes(
            manifest_url,
            ctx,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
            },
        )
    )
    layers = manifest.get("layers") or []
    if not layers:
        raise RuntimeError(f"Harbor OCI manifest missing layers for {HARBOR_REPO}:v{PLUGIN_VERSION}")

    blob_digest = layers[0]["digest"]
    blob_url = f"{HARBOR_HOST}/v2/{HARBOR_REPO}/blobs/{blob_digest}"
    archive_bytes = http_get_bytes(blob_url, ctx, headers={"Authorization": f"Bearer {token}"})

    actual_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    if actual_sha256 != EXPECTED_SHA256:
        raise RuntimeError(f"SSO-Auth ZIP SHA-256 mismatch: expected {EXPECTED_SHA256}, got {actual_sha256}")

    staging = Path(tempfile.mkdtemp(prefix=".sso-stage.", dir=str(PLUGINS_DIR)))
    old_dir = PLUGINS_DIR / ".SSO-Auth.old"
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = Path(info.filename)
                if rel.is_absolute() or ".." in rel.parts or "\\" in info.filename:
                    raise RuntimeError(f"Unsafe zip entry path: {info.filename!r}")
                target = (staging / rel).resolve()
                if staging.resolve() not in target.parents:
                    raise RuntimeError(f"Zip slip detected: {info.filename!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))

        if not (staging / "SSO-Auth.dll").is_file():
            raise RuntimeError("Extracted SSO-Auth archive is missing SSO-Auth.dll")
        (staging / ".sha256").write_text(f"{actual_sha256}\n", encoding="utf-8")

        if old_dir.exists():
            shutil.rmtree(old_dir)
        if PLUGIN_DIR.exists():
            PLUGIN_DIR.rename(old_dir)
        staging.rename(PLUGIN_DIR)
        if old_dir.exists():
            shutil.rmtree(old_dir)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    for sibling in PLUGINS_DIR.glob("SSO-Auth_*"):
        if sibling != PLUGIN_DIR and sibling.is_dir():
            shutil.rmtree(sibling)

    print(f"Installed verified SSO-Auth {PLUGIN_VERSION} plugin (sha256={actual_sha256}).")


def set_string_array(parent: ET.Element, tag: str, values: list[str]) -> None:
    """Replace an XML string[] element with the specified string values."""
    existing = parent.find(tag)
    if existing is not None:
        parent.remove(existing)
    arr = ET.SubElement(parent, tag)
    for val in values:
        item = ET.SubElement(arr, "string")
        item.text = val


def build_oid_config(
    existing_value: ET.Element | None,
    *,
    endpoint: str,
    client_id: str,
    client_secret: str,
    enable_all_folders: bool,
    roles: list[str],
    admin_roles: list[str],
) -> ET.Element:
    """Construct or update an OidConfig node while preserving runtime folder/link state."""
    preserved: dict[str, ET.Element] = {}
    if existing_value is not None:
        for tag in ("EnabledFolders", "EnableFolderRoles", "FolderRoleMappings", "CanonicalLinks"):
            found = existing_value.find(tag)
            if found is not None:
                preserved[tag] = found

    cfg = ET.Element("PluginConfiguration")
    set_text_child(cfg, "OidEndpoint", endpoint)
    set_text_child(cfg, "OidClientId", client_id)
    set_text_child(cfg, "OidSecret", client_secret)
    set_text_child(cfg, "Enabled", "true")
    set_text_child(cfg, "EnableAuthorization", "true")
    set_text_child(cfg, "EnableAllFolders", "true" if enable_all_folders else "false")
    set_text_child(cfg, "ApplyContentDownloadPermissionOnEveryLogin", "false")

    if "EnabledFolders" in preserved:
        cfg.append(preserved["EnabledFolders"])
    else:
        ET.SubElement(cfg, "EnabledFolders")

    set_string_array(cfg, "AdminRoles", admin_roles)
    set_text_child(cfg, "PreserveAdminPermissions", "false")
    set_string_array(cfg, "Roles", roles)

    if "EnableFolderRoles" in preserved:
        cfg.append(preserved["EnableFolderRoles"])
    else:
        set_text_child(cfg, "EnableFolderRoles", "false")

    set_text_child(cfg, "EnableLiveTvRoles", "false")
    set_text_child(cfg, "EnableLiveTv", "false")
    set_text_child(cfg, "EnableLiveTvManagement", "false")
    ET.SubElement(cfg, "LiveTvRoles")
    ET.SubElement(cfg, "LiveTvManagementRoles")

    if "FolderRoleMappings" in preserved:
        cfg.append(preserved["FolderRoleMappings"])
    else:
        ET.SubElement(cfg, "FolderRoleMappings")

    set_text_child(cfg, "RoleClaim", "groups")
    set_string_array(cfg, "OidScopes", ["openid", "profile", "email", "groups"])
    set_text_child(cfg, "OverrideDefaultScopes", "false")
    set_text_child(cfg, "SchemeOverride", "https")
    set_text_child(cfg, "NewPath", "true")

    if "CanonicalLinks" in preserved:
        cfg.append(preserved["CanonicalLinks"])
    else:
        ET.SubElement(cfg, "CanonicalLinks")

    set_text_child(cfg, "DefaultUsernameClaim", "preferred_username")
    set_text_child(cfg, "DisableHttps", "false")
    set_text_child(cfg, "DisablePushedAuthorization", "false")
    set_text_child(cfg, "DoNotValidateEndpoints", "false")
    set_text_child(cfg, "DoNotValidateIssuerName", "false")
    set_text_child(cfg, "DoNotLoadProfile", "false")
    return cfg


def ensure_sso_xml() -> None:
    """Seed or update SSO-Auth.xml using K0lin/jellyfin-plugin-sso v5.1.1 XML schema."""
    public_secret = PUBLIC_SECRET_PATH.read_text(encoding="utf-8").strip()
    internal_secret = INTERNAL_SECRET_PATH.read_text(encoding="utf-8").strip()
    if not public_secret or not internal_secret:
        raise RuntimeError("Missing Jellyfin OIDC client secrets.")

    SSO_CONFIG_XML.parent.mkdir(parents=True, exist_ok=True)
    saml_el: ET.Element | None = None
    existing_items: dict[str, ET.Element] = {}
    preserved_other_items: list[ET.Element] = []

    if SSO_CONFIG_XML.exists():
        tree = ET.parse(SSO_CONFIG_XML)
        root = tree.getroot()
        saml_el = root.find("SamlConfigs")
        oid_configs = root.find("OidConfigs")
        if oid_configs is not None:
            for item in oid_configs.findall("item"):
                key_str = item.findtext("./key/string")
                val_el = item.find("./value/PluginConfiguration")
                if key_str in ("authentik", "authentik-internal") and val_el is not None:
                    existing_items[key_str] = val_el
                elif key_str:
                    preserved_other_items.append(item)

    root = ET.Element("PluginConfiguration", {"xmlns:xsi": XSI_NS, "xmlns:xsd": XSD_NS})
    if saml_el is not None:
        root.append(saml_el)
    else:
        ET.SubElement(root, "SamlConfigs")

    oid_root = ET.SubElement(root, "OidConfigs")
    desired_providers = [
        (
            "authentik",
            build_oid_config(
                existing_items.get("authentik"),
                endpoint="https://authentik.auth.jackie.gg/application/o/jellyfin-public/",
                client_id="jellyfin-public",
                client_secret=public_secret,
                enable_all_folders=False,
                roles=["jellyfin"],
                admin_roles=[],
            ),
        ),
        (
            "authentik-internal",
            build_oid_config(
                existing_items.get("authentik-internal"),
                endpoint="https://internal.authentik.internal.tenants.platform.kube.internal.jackie.gg/application/o/jellyfin-internal/",
                client_id="jellyfin-internal",
                client_secret=internal_secret,
                enable_all_folders=True,
                roles=["jellyfin-admin"],
                admin_roles=["jellyfin-admin"],
            ),
        ),
    ]

    for name, cfg_el in desired_providers:
        item = ET.SubElement(oid_root, "item")
        key_el = ET.SubElement(item, "key")
        key_str = ET.SubElement(key_el, "string")
        key_str.text = name
        val_el = ET.SubElement(item, "value")
        val_el.append(cfg_el)

    for extra_item in preserved_other_items:
        oid_root.append(extra_item)

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    atomic_write_bytes(SSO_CONFIG_XML, buf.getvalue() + b"\n", 0o600)
    print(f"Wrote SSO-Auth configuration to {SSO_CONFIG_XML}.")


def ensure_branding_xml() -> None:
    """Ensure Jellyfin login page renders an Authentik OIDC SSO button via BrandingOptions."""
    ET.register_namespace("xsi", XSI_NS)
    ET.register_namespace("xsd", XSD_NS)
    BRANDING_XML.parent.mkdir(parents=True, exist_ok=True)
    if BRANDING_XML.exists():
        tree = ET.parse(BRANDING_XML)
        root = tree.getroot()
    else:
        root = ET.Element("BrandingOptions", {"xmlns:xsi": XSI_NS, "xmlns:xsd": XSD_NS})
        set_text_child(root, "SplashscreenEnabled", "false")
        tree = ET.ElementTree(root)

    set_text_child(root, "LoginDisclaimer", LOGIN_DISCLAIMER)
    set_text_child(root, "CustomCss", CUSTOM_CSS)
    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    atomic_write_bytes(BRANDING_XML, buf.getvalue() + b"\n", 0o644)
    print(f"Configured Authentik SSO login button in {BRANDING_XML}.")


def ensure_encoding_xml() -> None:
    """Declaratively enforce Intel HD 630 QSV, OpenCL tonemapping, HEVC, and transcode throttling."""
    ET.register_namespace("xsi", XSI_NS)
    ET.register_namespace("xsd", XSD_NS)
    ENCODING_XML.parent.mkdir(parents=True, exist_ok=True)
    if ENCODING_XML.exists():
        tree = ET.parse(ENCODING_XML)
        root = tree.getroot()
    else:
        root = ET.Element("EncodingOptions", {"xmlns:xsi": XSI_NS, "xmlns:xsd": XSD_NS})
        tree = ET.ElementTree(root)

    for tag, value in ENCODING_SETTINGS:
        set_text_child(root, tag, value)

    codecs = root.find("HardwareDecodingCodecs")
    if codecs is None:
        codecs = ET.SubElement(root, "HardwareDecodingCodecs")
    else:
        codecs.clear()
    for codec in HW_DECODING_CODECS:
        item = ET.SubElement(codecs, "string")
        item.text = codec

    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    atomic_write_bytes(ENCODING_XML, buf.getvalue() + b"\n", 0o644)
    print(f"Configured Jellyfin hardware transcoding options in {ENCODING_XML}.")


def ensure_api_key() -> None:
    """Declaratively sync the OpenBao-managed media-sync API key into Jellyfin's SQLite ApiKeys table."""
    if not JELLYFIN_API_KEY_PATH.is_file():
        return
    api_key = JELLYFIN_API_KEY_PATH.read_text(encoding="utf-8").strip()
    if not api_key:
        raise RuntimeError(f"Empty Jellyfin API key at {JELLYFIN_API_KEY_PATH}")
    if not JELLYFIN_DB.is_file():
        print(f"Jellyfin database not initialized at {JELLYFIN_DB}; skipping API key sync.")
        return

    with sqlite3.connect(str(JELLYFIN_DB), timeout=30.0) as conn:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ApiKeys'"
        ).fetchone()
        if table is None:
            print(f"ApiKeys table not present in {JELLYFIN_DB}; skipping API key sync.")
            return

        by_name = conn.execute(
            "SELECT Id, AccessToken FROM ApiKeys WHERE Name = ?",
            (MANAGED_API_KEY_NAME,),
        ).fetchone()
        by_token = conn.execute(
            "SELECT Id, Name FROM ApiKeys WHERE AccessToken = ?",
            (api_key,),
        ).fetchone()

        if by_name is not None:
            row_id, existing_token = by_name
            if existing_token == api_key:
                print(f"Managed Jellyfin API key ({MANAGED_API_KEY_NAME}) already up to date.")
                return
            if by_token is not None and by_token[0] != row_id:
                conn.execute("DELETE FROM ApiKeys WHERE Id = ?", (by_token[0],))
            conn.execute(
                "UPDATE ApiKeys SET AccessToken = ? WHERE Id = ?",
                (api_key, row_id),
            )
            conn.commit()
            print(f"Updated managed Jellyfin API key ({MANAGED_API_KEY_NAME}) in {JELLYFIN_DB}.")
            return

        if by_token is not None:
            conn.execute(
                "UPDATE ApiKeys SET Name = ? WHERE Id = ?",
                (MANAGED_API_KEY_NAME, by_token[0]),
            )
            conn.commit()
            print(f"Adopted existing Jellyfin API key row as {MANAGED_API_KEY_NAME} in {JELLYFIN_DB}.")
            return

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f0")
        conn.execute(
            "INSERT INTO ApiKeys (AccessToken, DateCreated, DateLastActivity, Name) VALUES (?, ?, ?, ?)",
            (api_key, now, now, MANAGED_API_KEY_NAME),
        )
        conn.commit()
        print(f"Seeded managed Jellyfin API key ({MANAGED_API_KEY_NAME}) in {JELLYFIN_DB}.")


def main() -> int:
    """Configure Jellyfin networking, transcoding, branding, API key, SSO-Auth plugin binary, and OIDC XML."""
    ctx = ssl.create_default_context(cafile=str(CA_BUNDLE))
    ensure_network_xml()
    ensure_encoding_xml()
    ensure_branding_xml()
    ensure_api_key()
    ensure_plugin_binary(ctx)
    ensure_sso_xml()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
