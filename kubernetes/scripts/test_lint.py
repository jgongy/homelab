#!/usr/bin/env python3
"""Unit tests for kubernetes/scripts/lint.py helpers and rightsizing-bot coverage wiring."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint


class LintScriptTests(unittest.TestCase):
    def test_cached_chart_path_normalization(self) -> None:
        cache_dir = Path("/tmp/charts-cache")
        self.assertEqual(
            lint.cached_chart_path(cache_dir, "gateway-helm", "v1.10.1"),
            cache_dir / "gateway-helm-1.10.1.tgz",
        )
        self.assertEqual(
            lint.cached_chart_path(cache_dir, "kamaji", "0.0.0+latest"),
            cache_dir / "kamaji-0.0.0_latest.tgz",
        )
        self.assertEqual(
            lint.cached_chart_path(cache_dir, "org/chart", "1.2.3"),
            cache_dir / "org_chart-1.2.3.tgz",
        )

    def test_read_oci_auth_parses_containers_and_docker_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            containers_auth = tmp / "containers-auth.json"
            docker_cfg = tmp / "docker-config.json"

            encoded = base64.b64encode(b"robot$pull:secret-pw").decode("ascii")
            containers_auth.write_text(
                json.dumps({"auths": {"https://harbor.platform.kube.internal.jackie.gg": {"auth": encoded}}}),
                encoding="utf-8",
            )
            self.assertEqual(
                lint.read_oci_auth("harbor.platform.kube.internal.jackie.gg", [containers_auth]),
                f"Basic {encoded}",
            )

            containers_auth.unlink()
            docker_cfg.write_text(
                json.dumps({"auths": {"harbor.platform.kube.internal.jackie.gg/artifacts": {"username": "u", "password": "p"}}}),
                encoding="utf-8",
            )
            expected = base64.b64encode(b"u:p").decode("ascii")
            self.assertEqual(
                lint.read_oci_auth("harbor.platform.kube.internal.jackie.gg", [containers_auth, docker_cfg]),
                f"Basic {expected}",
            )

    def test_lint_rightsizing_coverage_offline_and_strict_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            k8s_root = tmp / "kubernetes"
            charts_dir = tmp / "charts"
            k8s_root.mkdir()
            charts_dir.mkdir()

            recorded_cmds: list[list[str]] = []

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                recorded_cmds.append(cmd)
                if len(cmd) >= 3 and cmd[1:3] == ["image", "inspect"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="Verified rightsizing-bot coverage: 12 entries\n", stderr="")

            with mock.patch.dict(os.environ, {"RIGHTSIZING_LINT_IMAGE": "localhost/rightsizing-bot:test"}):
                with mock.patch("lint.detect_container_runtime", return_value="podman"):
                    with mock.patch("lint.subprocess.run", side_effect=fake_run):
                        errs = lint.lint_rightsizing_coverage(k8s_root, charts_dir=None, skip_remote_helm=True, jobs=8)
                        self.assertEqual(errs, [])
                        errs2 = lint.lint_rightsizing_coverage(k8s_root, charts_dir=charts_dir, skip_remote_helm=False, jobs=8)
                        self.assertEqual(errs2, [])

            run_calls = [c for c in recorded_cmds if len(c) > 1 and c[1] == "run"]
            self.assertEqual(len(run_calls), 2)

            offline_cmd = run_calls[0]
            self.assertIn("--network=none", offline_cmd)
            self.assertIn("--skip-remote-helm", offline_cmd)
            self.assertNotIn("--charts-dir", offline_cmd)
            self.assertEqual(offline_cmd[-3:], ["--jobs", "4", "--skip-remote-helm"])

            strict_cmd = run_calls[1]
            self.assertIn("--network=none", strict_cmd)
            self.assertNotIn("--skip-remote-helm", strict_cmd)
            self.assertIn(f"{charts_dir.resolve()}:/charts:ro", strict_cmd)
            self.assertIn("--charts-dir", strict_cmd)

    def test_lint_rightsizing_coverage_surfaces_container_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            k8s_root = Path(tmpdir) / "kubernetes"
            k8s_root.mkdir()

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                if len(cmd) >= 3 and cmd[1:3] == ["image", "inspect"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                return subprocess.CompletedProcess(
                    cmd,
                    1,
                    stdout="",
                    stderr="kubernetes/components/flux/instance.yaml:44: uncovered requests.memory\n",
                )

            with mock.patch("lint.detect_container_runtime", return_value="podman"):
                with mock.patch("lint.subprocess.run", side_effect=fake_run):
                    errs = lint.lint_rightsizing_coverage(k8s_root, charts_dir=None, skip_remote_helm=True, jobs=2)

            self.assertEqual(errs, ["kubernetes/components/flux/instance.yaml:44: uncovered requests.memory"])

    def test_lint_helm_reuses_and_populates_chart_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            k8s_root = tmp / "kubernetes"
            cache_dir = tmp / "cache"
            k8s_root.mkdir()
            cache_dir.mkdir()

            pre_cached = lint.cached_chart_path(cache_dir, "cached-chart", "1.0.0")
            pre_cached.write_bytes(b"cached-bytes")

            repo = lint.RepoSpec(repo_type="http", url="https://charts.example.com")
            state = lint.ClusterFluxState(
                name="kube-platform",
                dag_nodes={},
                kustomizations=[],
                artifact_dirs={},
                ag_count=0,
                releases=[
                    lint.HelmReleaseSpec(
                        cluster="kube-platform",
                        kustomization="cached",
                        name="cached",
                        namespace="default",
                        release_name="cached",
                        target_namespace="default",
                        source_kind="HelmRepository",
                        chart="cached-chart",
                        version="1.0.0",
                        repo=repo,
                        values_yamls=(),
                    ),
                    lint.HelmReleaseSpec(
                        cluster="kube-platform",
                        kustomization="fresh",
                        name="fresh",
                        namespace="default",
                        release_name="fresh",
                        target_namespace="default",
                        source_kind="HelmRepository",
                        chart="fresh-chart",
                        version="v2.1.0+1",
                        repo=repo,
                        values_yamls=(),
                    ),
                ],
                errors=[],
            )

            pulled_charts: list[list[str]] = []

            def fake_run_cmd(args: list[str], cwd: Path = k8s_root) -> str:
                pulled_charts.append(args)
                dest = Path(args[args.index("--destination") + 1])
                (dest / "fresh-chart-2.1.0_1.tgz").write_bytes(b"fresh-tgz-data")
                return ""

            with mock.patch.dict(os.environ, {"RIGHTSIZING_CHARTS_CACHE": str(cache_dir)}):
                with mock.patch("lint.run_cmd", side_effect=fake_run_cmd):
                    with mock.patch("lint.render_helm_release", return_value="---\napiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: ok\n"):
                        with mock.patch("lint.check_helm_secret_budget"):
                            with mock.patch("lint.lint_rightsizing_coverage", return_value=[]) as cov_mock:
                                errs = lint.lint_helm(k8s_root, {}, jobs=2, flux_states=[state])

            self.assertEqual(errs, [])
            # Only the uncached chart should trigger helm pull
            self.assertEqual(len(pulled_charts), 1)
            self.assertEqual(pulled_charts[0][0:3], ["helm", "pull", "fresh-chart"])
            expected_fresh = lint.cached_chart_path(cache_dir, "fresh-chart", "v2.1.0+1")
            self.assertTrue(expected_fresh.is_file())
            self.assertEqual(expected_fresh.read_bytes(), b"fresh-tgz-data")
            cov_mock.assert_called_once_with(k8s_root, charts_dir=cache_dir, skip_remote_helm=False, jobs=2)

    def test_pull_oci_image_stdlib_keeps_system_cas_and_handles_bearer_auth(self) -> None:
        cfg_bytes = b'{"architecture":"arm64","os":"linux"}'
        cfg_digest = f"sha256:{hashlib.sha256(cfg_bytes).hexdigest()}"

        layer_tar_buf = io.BytesIO()
        with tarfile.open(fileobj=layer_tar_buf, mode="w:gz") as ltf:
            ti = tarfile.TarInfo("hello.txt")
            ti.size = 5
            ltf.addfile(ti, io.BytesIO(b"world"))
        layer_bytes = layer_tar_buf.getvalue()
        layer_digest = f"sha256:{hashlib.sha256(layer_bytes).hexdigest()}"

        manifest_idx = json.dumps({
            "manifests": [{
                "digest": "sha256:child",
                "platform": {"os": "linux", "architecture": "arm64"},
            }]
        }).encode("utf-8")
        child_manifest = json.dumps({
            "config": {"digest": cfg_digest},
            "layers": [{"digest": layer_digest}],
        }).encode("utf-8")

        class _Resp:
            def __init__(self, body: bytes) -> None:
                self._body = body
                self.headers = {}

            def read(self) -> bytes:
                return self._body

            def __enter__(self) -> "_Resp":
                return self

            def __exit__(self, *_args: object) -> None:
                pass

        loaded_manifests: list[list[dict[str, object]]] = []

        class _FakeOpener:
            def open(self, req: object, timeout: int = 0) -> _Resp:
                url = getattr(req, "full_url")
                hdrs = {k.lower(): v for k, v in getattr(req, "headers", {}).items()}
                if url.endswith("/manifests/v0.2.0"):
                    if hdrs.get("authorization") != "Bearer tok-123":
                        raise urllib.error.HTTPError(
                            url,
                            401,
                            "Unauthorized",
                            {"WWW-Authenticate": 'Bearer realm="https://harbor.example/service/token",service="harbor-registry",scope="repository:artifacts/rightsizing-bot:pull"'},  # type: ignore[arg-type]
                            None,
                        )
                    return _Resp(manifest_idx)
                if "service/token" in url:
                    return _Resp(json.dumps({"token": "tok-123"}).encode("utf-8"))
                if url.endswith("/manifests/sha256:child"):
                    return _Resp(child_manifest)
                if url.endswith(f"/blobs/{cfg_digest}"):
                    return _Resp(cfg_bytes)
                if url.endswith(f"/blobs/{layer_digest}"):
                    return _Resp(layer_bytes)
                raise AssertionError(f"unexpected URL: {url}")

        def fake_run_cmd(args: list[str], **_kwargs: object) -> str:
            tar_idx = args.index("-i") + 1
            with tarfile.open(args[tar_idx], "r") as tf:
                names = tf.getnames()
                self.assertIn("manifest.json", names)
                self.assertIn("layers/00.tar", names)
                m = json.loads(tf.extractfile("manifest.json").read().decode("utf-8"))  # type: ignore[union-attr]
                loaded_manifests.append(m)
            return ""

        with tempfile.TemporaryDirectory() as tmpdir:
            ca_file = Path(tmpdir) / "ca.crt"
            ca_file.write_text("dummy-ca", encoding="utf-8")
            fake_ctx = mock.MagicMock()
            with mock.patch("lint.ssl.create_default_context", return_value=fake_ctx) as ctx_mock:
                with mock.patch("lint._target_oci_arch", return_value="arm64"):
                    with mock.patch("lint.read_oci_auth", return_value="Basic dXNlcjpwYXNz"):
                        with mock.patch("lint.urllib.request.build_opener", return_value=_FakeOpener()):
                            with mock.patch("lint.run_cmd", side_effect=fake_run_cmd):
                                lint.pull_oci_image_stdlib(
                                    "podman",
                                    "harbor.example/artifacts/rightsizing-bot:v0.2.0",
                                    ca_file,
                                )

        ctx_mock.assert_called_once_with()
        fake_ctx.load_verify_locations.assert_called_once_with(cafile=str(ca_file))
        self.assertEqual(loaded_manifests[0][0]["RepoTags"], ["harbor.example/artifacts/rightsizing-bot:v0.2.0"])

    def test_validate_argocd_apps_multi_source_helm_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir)
            k8s_root = repo_root / "kubernetes"
            app_kust_dir = k8s_root / "components" / "apps" / "clusters" / "kube-home" / "demo"
            chart_dir = k8s_root / "charts" / "demo"
            vals_dir = k8s_root / "components" / "demo" / "clusters" / "kube-oci" / "app" / "values"
            for p in (app_kust_dir, chart_dir / "templates", vals_dir):
                p.mkdir(parents=True)

            (chart_dir / "Chart.yaml").write_text("apiVersion: v2\nname: demo\nversion: 0.1.0\n", encoding="utf-8")
            (chart_dir / "values.yaml").write_text("containers: {}\n", encoding="utf-8")
            (chart_dir / "values.schema.json").write_text(
                json.dumps({
                    "type": "object",
                    "required": ["mem"],
                    "properties": {"mem": {"type": "string", "minLength": 1}},
                }),
                encoding="utf-8",
            )
            (chart_dir / "templates" / "cm.yaml").write_text(
                "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {{ .Release.Name }}\ndata:\n  mem: {{ .Values.mem | quote }}\n",
                encoding="utf-8",
            )
            (vals_dir / "_common.yaml").write_text("mem: 64Mi\n", encoding="utf-8")
            (vals_dir / "web.yaml").write_text("mem: 128Mi\n", encoding="utf-8")

            app_doc = """apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: demo
  namespace: argocd
spec:
  destination:
    name: kube-oci
    namespace: demo-ns
  sources:
    - repoURL: https://forgejo.platform.kube.internal.jackie.gg/homelab/homelab.git
      targetRevision: main
      ref: values
    - repoURL: https://forgejo.platform.kube.internal.jackie.gg/homelab/homelab.git
      targetRevision: main
      path: kubernetes/charts/demo
      helm:
        releaseName: web
        valueFiles:
          - $values/kubernetes/components/demo/clusters/kube-oci/app/values/_common.yaml
          - $values/kubernetes/components/demo/clusters/kube-oci/app/values/web.yaml
"""
            (app_kust_dir / "application.yaml").write_text(app_doc, encoding="utf-8")
            (app_kust_dir / "kustomization.yaml").write_text(
                "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - application.yaml\n",
                encoding="utf-8",
            )

            cache = {app_kust_dir.resolve(): app_doc}
            errs = lint.validate_argocd_apps(k8s_root, cache, jobs=2)
            self.assertEqual(errs, [])

            # Verify missing valueFile and mismatched targetRevision are caught
            bad_doc = app_doc.replace("targetRevision: main\n      path:", "targetRevision: dev\n      path:").replace(
                "web.yaml", "missing.yaml"
            )
            cache_bad = {app_kust_dir.resolve(): bad_doc}
            bad_errs = lint.validate_argocd_apps(k8s_root, cache_bad, jobs=2)
            self.assertTrue(any("mismatched targetRevision" in e for e in bad_errs), bad_errs)
            self.assertTrue(any("missing valueFile" in e for e in bad_errs), bad_errs)

            # Verify Chart values.schema.json violation surfaces via helm template
            (vals_dir / "bad.yaml").write_text("other: 1\n", encoding="utf-8")
            (vals_dir / "_empty.yaml").write_text("{}\n", encoding="utf-8")
            schema_doc = app_doc.replace("_common.yaml", "_empty.yaml").replace("web.yaml", "bad.yaml")
            schema_errs = lint.validate_argocd_apps(k8s_root, {app_kust_dir.resolve(): schema_doc}, jobs=2)
            self.assertTrue(any("ArgoCD Helm" in e for e in schema_errs), schema_errs)

    def test_main_runs_single_pass_all_and_skip_rightsizing(self) -> None:
        with mock.patch("lint.lint_static") as static_mock:
            with mock.patch("lint.lint_helm") as helm_mock:
                def fake_static(_root: Path, cache: dict[Path, str], _jobs: int, flux_states: list[object] | None = None, **_kwargs: object) -> list[str]:
                    cache[Path("cached")] = "ok"
                    if flux_states is not None:
                        flux_states.append("state-marker")
                    return []

                static_mock.side_effect = fake_static
                helm_mock.return_value = []

                self.assertEqual(lint.main(["all"]), 0)
                static_call = static_mock.call_args
                helm_call = helm_mock.call_args
                assert static_call is not None and helm_call is not None
                self.assertFalse(static_call.kwargs["run_rightsizing"])
                self.assertTrue(helm_call.kwargs["run_rightsizing"])
                self.assertIs(helm_call.args[1], static_call.args[1])
                self.assertIs(helm_call.args[3], static_call.args[3])

                static_mock.reset_mock()
                helm_mock.reset_mock()
                self.assertEqual(lint.main(["all", "--skip-rightsizing"]), 0)
                self.assertFalse(static_mock.call_args.kwargs["run_rightsizing"])
                self.assertFalse(helm_mock.call_args.kwargs["run_rightsizing"])

                static_mock.reset_mock()
                helm_mock.reset_mock()
                self.assertEqual(lint.main(["static"]), 0)
                self.assertTrue(static_mock.call_args.kwargs["run_rightsizing"])
                helm_mock.assert_not_called()

                static_mock.reset_mock()
                helm_mock.reset_mock()
                self.assertEqual(lint.main(["static", "--skip-rightsizing"]), 0)
                self.assertFalse(static_mock.call_args.kwargs["run_rightsizing"])
                helm_mock.assert_not_called()

                static_mock.reset_mock()
                helm_mock.reset_mock()
                self.assertEqual(lint.main(["helm", "--skip-rightsizing"]), 0)
                static_mock.assert_not_called()
                self.assertFalse(helm_mock.call_args.kwargs["run_rightsizing"])

    def test_ensure_lint_image_error_points_to_harbor_login(self) -> None:
        failed_inspect = subprocess.CompletedProcess(["podman"], 1, stdout="", stderr="missing")
        with mock.patch("lint.subprocess.run", return_value=failed_inspect):
            with mock.patch("lint.run_cmd", side_effect=RuntimeError("pull failed")):
                with mock.patch("lint.pull_oci_image_stdlib", side_effect=RuntimeError("401 unauthorized")):
                    with self.assertRaises(RuntimeError) as ctx:
                        lint.ensure_lint_image("podman", lint.DEFAULT_RIGHTSIZING_IMAGE, Path("/tmp/ca.crt"))
        msg = str(ctx.exception)
        self.assertIn("task lint:harbor-login", msg)
        self.assertIn("RIGHTSIZING_LINT_IMAGE", msg)

    def test_check_ks_patch_overrides_catches_silent_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            d = Path(tmpdir)
            (d / "crds.yaml").write_text(
                "apiVersion: kustomize.toolkit.fluxcd.io/v1\n"
                "kind: Kustomization\n"
                "metadata:\n"
                "  name: demo-crds\n"
                "  namespace: flux-system\n"
                "spec:\n"
                "  prune: false\n",
                encoding="utf-8",
            )
            rendered = [{
                "apiVersion": "kustomize.toolkit.fluxcd.io/v1",
                "kind": "Kustomization",
                "metadata": {"name": "demo-crds", "namespace": "flux-system"},
                "spec": {"prune": True},
            }]
            errs: list[str] = []
            lint._check_ks_patch_overrides(d, "demo", rendered, errs)
            self.assertEqual(len(errs), 1)
            self.assertIn("spec.prune=False", errs[0])

            rendered[0]["spec"]["prune"] = False
            errs.clear()
            lint._check_ks_patch_overrides(d, "demo", rendered, errs)
            self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main()
