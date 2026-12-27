#!/usr/bin/env python3
"""Unit tests for harbor-login.py."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock


def _load_harbor_login():
    script_path = Path(__file__).with_name("harbor-login.py")
    spec = importlib.util.spec_from_file_location("harbor_login", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harbor_login = _load_harbor_login()


class _FakeResponse:
    """Minimal context-managed urllib HTTP response double."""

    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        pass


class HarborLoginTests(unittest.TestCase):
    def test_write_auth_file_creates_0600_and_preserves_existing_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            auth_dir = Path(tmpdir) / "containers"
            auth_dir.mkdir(mode=0o755)
            auth_file = auth_dir / "auth.json"
            auth_file.write_text(
                json.dumps(
                    {
                        "auths": {"other.example": {"auth": "b3RoZXI6dG9r"}},
                        "HttpHeaders": {"User-Agent": "test-client"},
                    }
                ),
                encoding="utf-8",
            )
            os.chmod(auth_file, 0o644)

            harbor_login.write_auth_file(auth_file, "harbor.example", "robot$artifacts-pull", "s3cr3t-pw")

            self.assertEqual(stat.S_IMODE(auth_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(auth_file.stat().st_mode), 0o600)
            data = json.loads(auth_file.read_text(encoding="utf-8"))
            self.assertEqual(data["HttpHeaders"], {"User-Agent": "test-client"})
            self.assertEqual(data["auths"]["other.example"], {"auth": "b3RoZXI6dG9r"})
            decoded = base64.b64decode(data["auths"]["harbor.example"]["auth"]).decode("utf-8")
            self.assertEqual(decoded, "robot$artifacts-pull:s3cr3t-pw")

    def test_verify_harbor_credentials_bearer_flow_and_no_secret_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ca_file = Path(tmpdir) / "ca.crt"
            ca_file.write_text("dummy-ca", encoding="utf-8")
            fake_ctx = mock.MagicMock()

            requests_seen: list[tuple[str, dict[str, str]]] = []

            def fake_urlopen(req, context=None, timeout=0):  # noqa: ANN001
                self.assertIs(context, fake_ctx)
                headers = {k.lower(): v for k, v in req.headers.items()}
                requests_seen.append((req.full_url, headers))
                if req.full_url == "https://harbor.example/v2/":
                    if headers.get("authorization") == "Bearer tok-xyz":
                        return _FakeResponse(200)
                    raise urllib.error.HTTPError(
                        req.full_url,
                        401,
                        "Unauthorized",
                        {"WWW-Authenticate": 'Bearer realm="https://harbor.example/service/token",service="harbor-registry"'},  # type: ignore[arg-type]
                        io.BytesIO(b""),
                    )
                if req.full_url.startswith("https://harbor.example/service/token"):
                    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
                    self.assertEqual(qs.get("service"), ["harbor-registry"])
                    self.assertEqual(qs.get("scope"), ["repository:artifacts/rightsizing-bot:pull"])
                    expected_basic = base64.b64encode(b"robot$artifacts-pull:super-secret").decode("ascii")
                    self.assertEqual(headers.get("authorization"), f"Basic {expected_basic}")
                    return _FakeResponse(200, json.dumps({"token": "tok-xyz"}).encode("utf-8"))
                raise AssertionError(f"Unexpected URL requested: {req.full_url}")

            with mock.patch.object(harbor_login.ssl, "create_default_context", return_value=fake_ctx) as ctx_mock:
                with mock.patch.object(harbor_login.urllib.request, "urlopen", side_effect=fake_urlopen):
                    harbor_login.verify_harbor_credentials(
                        registry="harbor.example",
                        username="robot$artifacts-pull",
                        password="super-secret",
                        ca_file=ca_file,
                        verify_repo="artifacts/rightsizing-bot",
                    )

            ctx_mock.assert_called_once_with()
            fake_ctx.load_verify_locations.assert_called_once_with(cafile=str(ca_file))
            self.assertEqual(len(requests_seen), 3)

            def failing_urlopen(req, context=None, timeout=0):  # noqa: ANN001
                if req.full_url == "https://harbor.example/v2/":
                    raise urllib.error.HTTPError(
                        req.full_url,
                        401,
                        "Unauthorized",
                        {"WWW-Authenticate": 'Bearer realm="https://harbor.example/service/token",service="harbor-registry"'},  # type: ignore[arg-type]
                        io.BytesIO(b""),
                    )
                raise urllib.error.URLError("dial failed with credential super-secret")

            with mock.patch.object(harbor_login.ssl, "create_default_context", return_value=fake_ctx):
                with mock.patch.object(harbor_login.urllib.request, "urlopen", side_effect=failing_urlopen):
                    with self.assertRaises(RuntimeError) as err_ctx:
                        harbor_login.verify_harbor_credentials(
                            registry="harbor.example",
                            username="robot$artifacts-pull",
                            password="super-secret",
                            ca_file=ca_file,
                        )
            self.assertNotIn("super-secret", str(err_ctx.exception))

    def test_fetch_secret_password_decodes_and_strips_crlf(self) -> None:
        encoded = base64.b64encode(b"my-robot-secret\r\n").decode("ascii")
        with mock.patch.object(
            harbor_login.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["kubectl"], 0, stdout=encoded, stderr=""),
        ):
            self.assertEqual(
                harbor_login.fetch_secret_password("harbor", "harbor-artifacts-pull", "password"),
                "my-robot-secret",
            )

        with mock.patch.object(
            harbor_login.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["kubectl"], 1, stdout="", stderr="forbidden"),
        ):
            with self.assertRaises(RuntimeError) as err_ctx:
                harbor_login.fetch_secret_password("harbor", "harbor-artifacts-pull", "password")
        self.assertIn("kubectl failed", str(err_ctx.exception))


if __name__ == "__main__":
    unittest.main()
