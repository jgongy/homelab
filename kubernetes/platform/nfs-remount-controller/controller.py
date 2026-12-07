#!/usr/bin/env python3
"""Minimal Kubernetes controller that deletes opted-in pods hitting stale NFS mounts."""

from __future__ import annotations

import datetime
import http.client
import json
import os
from pathlib import Path
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

LABEL_KEY = "storage.homelab/nfs-remount"
LABEL_SELECTOR = urllib.parse.quote(f"{LABEL_KEY}=true", safe="")
MARKER = "NFS_REMOUNT_REQUIRED"
MIN_AGE_SECONDS = 20
DEDUP_SECONDS = 30
TOKEN_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
CA_PATH = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")


def apiserver_base_url() -> str:
    """Build the in-cluster HTTPS Kubernetes API base URL."""
    host = os.environ.get("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"https://{host}:{port}"


def load_ssl_context() -> ssl.SSLContext:
    """Create TLS context trusting the in-cluster service account CA."""
    return ssl.create_default_context(cafile=str(CA_PATH))


def load_token() -> str:
    """Read current projected service account bearer token."""
    return TOKEN_PATH.read_text(encoding="utf-8").strip()


def needs_remount(pod: dict) -> bool:
    """Return True when a ReplicaSet-owned opted-in pod reports NFS_REMOUNT_REQUIRED."""
    meta = pod.get("metadata") or {}
    labels = meta.get("labels") or {}
    if labels.get(LABEL_KEY) != "true":
        return False
    if meta.get("deletionTimestamp"):
        return False

    owners = meta.get("ownerReferences") or []
    if not any(owner.get("kind") == "ReplicaSet" for owner in owners):
        return False

    created_raw = meta.get("creationTimestamp")
    if not created_raw:
        return False
    created = datetime.datetime.fromisoformat(created_raw)
    age = (datetime.datetime.now(datetime.timezone.utc) - created).total_seconds()
    if age < MIN_AGE_SECONDS:
        return False

    status = pod.get("status") or {}
    statuses = list(status.get("containerStatuses") or []) + list(
        status.get("initContainerStatuses") or []
    )
    for cs in statuses:
        for state_key in ("state", "lastState"):
            terminated = (cs.get(state_key) or {}).get("terminated") or {}
            if MARKER in (terminated.get("message") or ""):
                return True
    return False


def delete_pod(
    base_url: str, ctx: ssl.SSLContext, pod: dict, recently_deleted: dict[str, float]
) -> None:
    """Delete a stale ReplicaSet pod with per-UID deduplication."""
    meta = pod.get("metadata") or {}
    ns = meta.get("namespace")
    name = meta.get("name")
    uid = meta.get("uid")
    if not ns or not name or not uid:
        return

    now = time.monotonic()
    last = recently_deleted.get(uid)
    if last is not None and (now - last) < DEDUP_SECONDS:
        return

    req = urllib.request.Request(
        f"{base_url}/api/v1/namespaces/{urllib.parse.quote(ns)}/pods/{urllib.parse.quote(name)}",
        method="DELETE",
        headers={
            "Authorization": f"Bearer {load_token()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        data=b"{}",
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=15):
            recently_deleted[uid] = now
            print(f"Deleted pod {ns}/{name} (uid={uid}) for NFS remount.")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            recently_deleted[uid] = now
            return
        print(
            f"Failed to delete pod {ns}/{name}: HTTP {exc.code}",
            file=sys.stderr,
        )
    except (urllib.error.URLError, TimeoutError, http.client.HTTPException) as exc:
        print(f"Failed to delete pod {ns}/{name}: {exc}", file=sys.stderr)


def prune_dedup(recently_deleted: dict[str, float]) -> None:
    """Drop expired entries from the UID deduplication cache."""
    cutoff = time.monotonic() - DEDUP_SECONDS
    stale = [uid for uid, ts in recently_deleted.items() if ts < cutoff]
    for uid in stale:
        del recently_deleted[uid]


def list_pods(base_url: str, ctx: ssl.SSLContext) -> tuple[list[dict], str]:
    """List labeled pods and return items plus resourceVersion."""
    url = f"{base_url}/api/v1/pods?labelSelector={LABEL_SELECTOR}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {load_token()}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, context=ctx, timeout=20) as resp:
        data = json.load(resp)
    rv = (data.get("metadata") or {}).get("resourceVersion", "")
    return list(data.get("items") or []), rv


def watch_pods(
    base_url: str, ctx: ssl.SSLContext, resource_version: str, recently_deleted: dict[str, float]
) -> None:
    """Stream watch events for labeled pods for up to 60 seconds."""
    url = (
        f"{base_url}/api/v1/pods?watch=1&labelSelector={LABEL_SELECTOR}"
        f"&resourceVersion={urllib.parse.quote(resource_version)}&timeoutSeconds=60"
    )
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {load_token()}",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, context=ctx, timeout=75) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line:
                continue
            event = json.loads(line)
            ev_type = event.get("type")
            obj = event.get("object") or {}
            if ev_type == "ERROR":
                code = obj.get("code")
                print(f"Watch returned ERROR (code={code}); resetting list.", file=sys.stderr)
                return
            if ev_type in ("ADDED", "MODIFIED") and needs_remount(obj):
                delete_pod(base_url, ctx, obj, recently_deleted)


def main() -> int:
    """Continuously list and watch opted-in NFS client pods."""
    base_url = apiserver_base_url()
    ctx = load_ssl_context()
    recently_deleted: dict[str, float] = {}
    print(f"Starting nfs-remount-controller watching {LABEL_KEY}=true.")

    while True:
        prune_dedup(recently_deleted)
        try:
            pods, rv = list_pods(base_url, ctx)
            for pod in pods:
                if needs_remount(pod):
                    delete_pod(base_url, ctx, pod, recently_deleted)
            if rv:
                watch_pods(base_url, ctx, rv, recently_deleted)
            else:
                time.sleep(5)
        except urllib.error.HTTPError as exc:
            print(f"Kubernetes API HTTP error {exc.code}; retrying in 2s.", file=sys.stderr)
            time.sleep(2)
        except (
            urllib.error.URLError,
            TimeoutError,
            http.client.HTTPException,
            json.JSONDecodeError,
            OSError,
        ) as exc:
            print(f"Kubernetes API error ({exc}); retrying in 5s.", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
