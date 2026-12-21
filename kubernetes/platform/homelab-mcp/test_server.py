#!/usr/bin/env python3
"""Unit tests for the read-only homelab-mcp server."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
from pathlib import Path
import threading
import time
import unittest
import urllib.error
import urllib.request

SERVER_PATH = Path(__file__).resolve().parent / "app" / "server.py"
SPEC = importlib.util.spec_from_file_location("homelab_mcp_server", SERVER_PATH)
assert SPEC and SPEC.loader
mcp = importlib.util.module_from_spec(SPEC)
import sys
sys.modules[SPEC.name] = mcp
SPEC.loader.exec_module(mcp)


def make_jwt(claims: dict) -> str:
    """Encode an unsigned test JWT matching base64url structure."""
    hdr = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').decode("ascii").rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(b"testsig").decode("ascii").rstrip("=")
    return f"{hdr}.{body}.{sig}"


class FakeAuthentikHandler(BaseHTTPRequestHandler):
    """Stub Authentik /application/o/userinfo/ responder."""

    responses: dict[str, tuple[int, dict]] = {}

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        status, payload = self.responses.get(token, (401, {"error": "invalid_token"}))
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class FakeK8sClient(mcp.K8sClient):
    """In-memory stub K8sClient returning synthetic cluster payloads."""

    def request(self, cluster: str, path: str, accept: str = "application/json") -> tuple[int, str]:
        if "/secrets" in path:
            return 403, '{"kind":"Status","status":"Failure","code":403}'
        if path.startswith("/api/v1") and "/pods/" in path and "/log" in path:
            if "application/json" not in accept:
                return 406, '{"kind":"Status","code":406,"reason":"NotAcceptable"}'
            return 200, "2026-12-21T00:00:00Z line-one\n2026-12-21T00:00:01Z needle-match\n"
        if path.startswith("/apis/external-secrets.io/v1/") and "/externalsecrets" in path:
            return 200, json.dumps({
                "kind": "ExternalSecretList",
                "items": [
                    {
                        "metadata": {"name": "authentik-oidc-blueprints", "namespace": "authentik", "creationTimestamp": "2026-12-21T00:00:00Z"},
                        "status": {"conditions": [{"type": "Ready", "status": "True", "reason": "SecretSynced"}]},
                    }
                ],
            })
        if path.startswith("/apis/external-secrets.io/v1alpha1/") and "/pushsecrets" in path:
            return 200, json.dumps({
                "kind": "PushSecretList",
                "items": [
                    {
                        "metadata": {"name": "push-agent-readonly-client-tls", "namespace": "tenant-dmz", "creationTimestamp": "2026-12-21T00:00:00Z"},
                        "status": {"conditions": [{"type": "Ready", "status": "True", "reason": "Synced"}]},
                    }
                ],
            })
        if path.startswith("/apis/redhatcop.redhat.io/v1alpha1/") and "/randomsecrets" in path:
            return 200, json.dumps({
                "kind": "RandomSecretList",
                "items": [
                    {
                        "metadata": {"name": "authentik-oidc-flux", "namespace": "openbao", "creationTimestamp": "2026-12-21T00:00:00Z"},
                        "status": {"conditions": [{"type": "ReconcileSuccessful", "status": "True", "reason": "LastReconcileCycleSucceded"}]},
                    }
                ],
            })
        if path.startswith("/api/v1") and "/events" in path:
            return 200, json.dumps({
                "kind": "EventList",
                "items": [
                    {
                        "metadata": {"name": "ev-1", "namespace": "default", "creationTimestamp": "2026-12-21T00:00:00Z"},
                        "type": "Warning",
                        "reason": "BackOff",
                        "count": 2,
                        "involvedObject": {"kind": "Pod", "name": "app-0"},
                        "message": "Back-off restarting failed container",
                    }
                ],
            })
        if path.startswith("/api/v1") and "/pods" in path:
            return 200, json.dumps({
                "kind": "PodList",
                "items": [
                    {
                        "metadata": {
                            "name": f"pod-{cluster}",
                            "namespace": "default",
                            "creationTimestamp": "2026-12-21T00:00:00Z",
                            "managedFields": [{"manager": "kubelet"}],
                        },
                        "spec": {"nodeName": f"node-{cluster}"},
                        "status": {"phase": "Running", "containerStatuses": [{"ready": True, "restartCount": 0}]},
                    }
                ],
            })
        if path.startswith("/apis/kustomize.toolkit.fluxcd.io/v1/"):
            return 200, json.dumps({
                "kind": "KustomizationList",
                "items": [
                    {
                        "metadata": {"name": "ks-test", "namespace": "flux-system"},
                        "status": {
                            "conditions": [{"type": "Ready", "status": "True", "reason": "Succeeded"}],
                            "lastAppliedRevision": "refs/heads/main@sha1:abc123",
                        },
                    }
                ],
            })
        if path.startswith("/api/v1/namespaces/monitoring/services/http:vmalertmanager-vm:9093/proxy/api/v2/alerts"):
            return 200, json.dumps([
                {
                    "labels": {"alertname": "InternalHighCPU", "cluster": "kube-internal", "severity": "warning"},
                    "annotations": {"summary": "Internal CPU high"},
                    "status": {"state": "active"},
                    "startsAt": "2026-12-21T00:00:00Z",
                },
                {
                    "labels": {"alertname": "DmzPodCrashLoop", "cluster": "kube-dmz", "severity": "critical"},
                    "annotations": {"summary": "DMZ pod restarting"},
                    "status": {"state": "active"},
                    "startsAt": "2026-12-21T00:01:00Z",
                },
                {
                    "labels": {"alertname": "OciDown", "cluster": "kube-oci", "severity": "critical"},
                    "annotations": {"summary": "OCI node down"},
                    "status": {"state": "active"},
                    "startsAt": "2026-12-21T00:02:00Z",
                },
            ])
        if path.startswith("/api/v1/namespaces/monitoring/services/http:vmauth-") and "/proxy/api/v1/query" in path:
            qtype = "matrix" if "/query_range" in path else "vector"
            return 200, json.dumps({
                "status": "success",
                "data": {"resultType": qtype, "result": [{"metric": {"job": "tenant-stub"}, "value": [1, "1"]}]},
            })
        if path.startswith("/apis/"):
            return 200, json.dumps({"kind": "List", "items": []})
        return 404, '{"kind":"Status","code":404}'

    def request_http(self, url: str, accept: str = "application/json") -> tuple[int, str]:
        if "/api/v2/alerts" in url:
            return 200, json.dumps([
                {
                    "labels": {"alertname": "PlatformCertExpiring", "cluster": "kube-platform", "severity": "warning"},
                    "annotations": {"summary": "Platform cert expiring soon"},
                    "status": {"state": "active"},
                    "startsAt": "2026-12-21T00:00:00Z",
                }
            ])
        if "/api/v1/query" in url:
            qtype = "matrix" if "/query_range" in url else "vector"
            return 200, json.dumps({
                "status": "success",
                "data": {"resultType": qtype, "result": [{"metric": {"job": "platform-stub"}, "value": [1, "1"]}]},
            })
        return 404, '{"status":"error"}'


class HomelabMcpServerTest(unittest.TestCase):
    """End-to-end HTTP, OAuth TTL/group enforcement, and tool behavior tests."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.ak_srv = HTTPServer(("127.0.0.1", 0), FakeAuthentikHandler)
        cls.ak_thread = threading.Thread(target=cls.ak_srv.serve_forever, daemon=True)
        cls.ak_thread.start()
        ak_port = cls.ak_srv.server_address[1]

        now = int(time.time())
        cls.issuer = "https://authentik.platform.kube.internal.jackie.gg/application/o/homelab-mcp/"
        cls.tok_admin = make_jwt({"iss": cls.issuer, "aud": "homelab-mcp", "iat": now, "exp": now + 36000, "sub": "jackie"})
        cls.tok_dmz = make_jwt({"iss": cls.issuer, "aud": "homelab-mcp", "iat": now, "exp": now + 3600, "sub": "dmz-ro"})
        cls.tok_user = make_jwt({"iss": cls.issuer, "aud": "homelab-mcp", "iat": now, "exp": now + 3600, "sub": "plain"})
        cls.tok_over_ttl = make_jwt({"iss": cls.issuer, "aud": "homelab-mcp", "iat": now, "exp": now + 40000, "sub": "long"})
        cls.tok_expired = make_jwt({"iss": cls.issuer, "aud": "homelab-mcp", "iat": now - 7200, "exp": now - 60, "sub": "old"})
        cls.tok_wrong_aud = make_jwt({"iss": cls.issuer, "aud": "grafana", "iat": now, "exp": now + 3600, "sub": "x"})
        cls.tok_wrong_iss = make_jwt({"iss": "https://evil.example/", "aud": "homelab-mcp", "iat": now, "exp": now + 3600, "sub": "x"})

        FakeAuthentikHandler.responses = {
            cls.tok_admin: (200, {"preferred_username": "jackie-admin", "groups": ["admins", "readonly-admins"]}),
            cls.tok_dmz: (200, {"preferred_username": "dmz-viewer", "groups": ["readonly-admins-dmz"]}),
            cls.tok_user: (200, {"preferred_username": "plain-user", "groups": ["client-users"]}),
        }

        cfg = mcp.ServerConfig(
            listen_host="127.0.0.1",
            listen_port=0,
            public_url="https://mcp.platform.kube.internal.jackie.gg/mcp",
            issuer=cls.issuer,
            audience="homelab-mcp",
            authentik_userinfo_url=f"http://127.0.0.1:{ak_port}/application/o/userinfo/",
            userinfo_cache_seconds=0,
        )
        cls.mcp_srv = mcp.create_http_server(cfg, k8s=FakeK8sClient(cfg))
        cls.mcp_thread = threading.Thread(target=cls.mcp_srv.serve_forever, daemon=True)
        cls.mcp_thread.start()
        cls.base = f"http://127.0.0.1:{cls.mcp_srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.mcp_srv.shutdown()
        cls.mcp_srv.server_close()
        cls.ak_srv.shutdown()
        cls.ak_srv.server_close()

    def _get(self, path: str) -> tuple[int, str, dict]:
        try:
            with urllib.request.urlopen(f"{self.base}{path}", timeout=3) as r:
                return r.status, r.read().decode(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), dict(e.headers)

    def _post_mcp(self, body: dict, token: str | None = None) -> tuple[int, dict | None, dict]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(f"{self.base}/mcp", data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                raw = r.read().decode()
                return r.status, (json.loads(raw) if raw else None), dict(r.headers)
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            return e.code, (json.loads(raw) if raw else None), dict(e.headers)

    def test_health_and_rfc9728_metadata(self) -> None:
        st, body, _ = self._get("/healthz")
        self.assertEqual(st, 200)
        self.assertEqual(body.strip(), "ok")
        for wk in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            st, body, _ = self._get(wk)
            self.assertEqual(st, 200)
            doc = json.loads(body)
            self.assertEqual(doc["resource"], "https://mcp.platform.kube.internal.jackie.gg/mcp")
            self.assertEqual(doc["authorization_servers"], [self.issuer])

    def test_auth_rejections(self) -> None:
        st, _, hdrs = self._post_mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(st, 401)
        self.assertIn("resource_metadata=", hdrs.get("WWW-Authenticate", ""))

        for bad_tok in (self.tok_over_ttl, self.tok_expired, self.tok_wrong_aud, self.tok_wrong_iss, "not-a-jwt"):
            st, _, _ = self._post_mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=bad_tok)
            self.assertEqual(st, 401)

        st, _, _ = self._post_mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, token=self.tok_user)
        self.assertEqual(st, 403)

    def test_mcp_protocol_and_tools(self) -> None:
        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            token=self.tok_admin,
        )
        self.assertEqual(st, 200)
        self.assertEqual(doc["result"]["protocolVersion"], "2025-06-18")

        st, doc, _ = self._post_mcp({"jsonrpc": "2.0", "method": "notifications/initialized"}, token=self.tok_admin)
        self.assertEqual(st, 202)
        self.assertIsNone(doc)

        st, doc, _ = self._post_mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, token=self.tok_admin)
        self.assertEqual(st, 200)
        names = [t["name"] for t in doc["result"]["tools"]]
        self.assertEqual(names, ["k8s_get", "k8s_logs", "k8s_events", "flux_status", "vm_query", "alertmanager_alerts"])

        for cluster in ("platform", "internal", "dmz", "oci"):
            st, doc, _ = self._post_mcp(
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "k8s_get", "arguments": {"cluster": cluster, "resource": "pods"}}},
                token=self.tok_admin,
            )
            self.assertEqual(st, 200)
            self.assertFalse(doc["result"]["isError"])
            payload = json.loads(doc["result"]["content"][0]["text"])
            self.assertEqual(payload["items"][0]["name"], f"pod-{cluster}")

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "k8s_logs", "arguments": {"cluster": "platform", "namespace": "default", "pod": "app", "grep": "needle"}}},
            token=self.tok_admin,
        )
        self.assertIn("needle-match", doc["result"]["content"][0]["text"])
        self.assertNotIn("line-one", doc["result"]["content"][0]["text"])

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "k8s_events", "arguments": {"cluster": "platform", "only_warnings": True}}},
            token=self.tok_admin,
        )
        self.assertFalse(doc["result"]["isError"])
        self.assertEqual(json.loads(doc["result"]["content"][0]["text"])["events"][0]["reason"], "BackOff")

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "flux_status", "arguments": {"cluster": "all"}}},
            token=self.tok_admin,
        )
        self.assertFalse(doc["result"]["isError"])
        self.assertGreaterEqual(json.loads(doc["result"]["content"][0]["text"])["count"], 1)

        for cluster, expected_job in (
            ("platform", "platform-stub"),
            ("internal", "tenant-stub"),
            ("dmz", "tenant-stub"),
            ("oci", "tenant-stub"),
        ):
            st, doc, _ = self._post_mcp(
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "vm_query", "arguments": {"cluster": cluster, "query": "up"}}},
                token=self.tok_admin,
            )
            self.assertEqual(st, 200)
            self.assertFalse(doc["result"]["isError"])
            res = json.loads(doc["result"]["content"][0]["text"])
            self.assertEqual(res["data"]["resultType"], "vector")
            self.assertEqual(res["data"]["result"][0]["metric"]["job"], expected_job)

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "vm_query", "arguments": {"cluster": "platform", "query": "up", "start": "1", "end": "2", "step": "30s"}}},
            token=self.tok_admin,
        )
        self.assertFalse(doc["result"]["isError"])
        self.assertEqual(json.loads(doc["result"]["content"][0]["text"])["data"]["resultType"], "matrix")

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "alertmanager_alerts", "arguments": {"cluster": "all"}}},
            token=self.tok_admin,
        )
        self.assertFalse(doc["result"]["isError"])
        alerts = json.loads(doc["result"]["content"][0]["text"])
        self.assertEqual(alerts["count"], 4)

    def test_cluster_isolation_and_secret_blocking(self) -> None:
        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "k8s_get", "arguments": {"cluster": "dmz", "resource": "pods"}}},
            token=self.tok_dmz,
        )
        self.assertEqual(st, 200)
        self.assertFalse(doc["result"]["isError"])

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "k8s_get", "arguments": {"cluster": "internal", "resource": "pods"}}},
            token=self.tok_dmz,
        )
        self.assertTrue(doc["result"]["isError"])
        self.assertIn("Forbidden", doc["result"]["content"][0]["text"])

        for res_name, expected_name, extra_key, extra_val in (
            ("externalsecrets", "authentik-oidc-blueprints", "ready", "True"),
            ("pushsecrets", "push-agent-readonly-client-tls", "ready", "True"),
            ("randomsecrets", "authentik-oidc-flux", "condition", "ReconcileSuccessful"),
        ):
            st, doc, _ = self._post_mcp(
                {"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "k8s_get", "arguments": {"cluster": "platform", "resource": res_name}}},
                token=self.tok_admin,
            )
            self.assertEqual(st, 200)
            self.assertFalse(doc["result"]["isError"], f"Expected allowed for {res_name!r}: {doc}")
            payload = json.loads(doc["result"]["content"][0]["text"])
            self.assertEqual(payload["items"][0]["name"], expected_name)
            self.assertEqual(payload["items"][0][extra_key], extra_val)

        for bad_res in ("secrets", "secret", "sec", "../secrets", "pods/exec"):
            st, doc, _ = self._post_mcp(
                {"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "k8s_get", "arguments": {"cluster": "platform", "resource": bad_res}}},
                token=self.tok_admin,
            )
            self.assertTrue(doc["result"]["isError"], f"Expected block for {bad_res!r}")

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 14, "method": "tools/call", "params": {"name": "vm_query", "arguments": {"cluster": "dmz", "query": "up"}}},
            token=self.tok_dmz,
        )
        self.assertFalse(doc["result"]["isError"])

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 15, "method": "tools/call", "params": {"name": "vm_query", "arguments": {"cluster": "internal", "query": "up"}}},
            token=self.tok_dmz,
        )
        self.assertTrue(doc["result"]["isError"])
        self.assertIn("Forbidden", doc["result"]["content"][0]["text"])

        for scope in ("dmz", "all"):
            st, doc, _ = self._post_mcp(
                {"jsonrpc": "2.0", "id": 16, "method": "tools/call", "params": {"name": "alertmanager_alerts", "arguments": {"cluster": scope}}},
                token=self.tok_dmz,
            )
            self.assertFalse(doc["result"]["isError"])
            payload = json.loads(doc["result"]["content"][0]["text"])
            self.assertEqual([a["alertname"] for a in payload["alerts"]], ["DmzPodCrashLoop"])

        st, doc, _ = self._post_mcp(
            {"jsonrpc": "2.0", "id": 17, "method": "tools/call", "params": {"name": "alertmanager_alerts", "arguments": {"cluster": "platform"}}},
            token=self.tok_dmz,
        )
        self.assertTrue(doc["result"]["isError"])
        self.assertIn("Forbidden", doc["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
