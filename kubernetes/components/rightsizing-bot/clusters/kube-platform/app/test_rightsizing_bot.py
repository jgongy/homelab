#!/usr/bin/env python3
"""Unit tests for rightsizing_bot recommendation logic, quantization telemetry, YAML patching, and workloads.json anchors."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import sys
from typing import Any
import unittest

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "kubernetes").is_dir())
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import rightsizing_bot as rb


def make_sample(
    *,
    cluster: str = "kube-platform",
    namespace: str = "monitoring",
    workload: str = "app",
    container: str = "app",
    current_mib: int = 128,
    p99_ws_mib: float = 0.0,
    max_ws_mib: float = 0.0,
    vpa_target_mib: float = 0.0,
    vpa_upper_mib: float = 0.0,
    vpa_days: int = 0,
    limit_mib: int = 0,
    oom_14d: bool = False,
    instances: tuple[tuple[str, str, int], ...] = (),
    observed_days: int = 0,
) -> rb.WorkloadSample:
    """Create a WorkloadSample fixture with sensible defaults."""
    return rb.WorkloadSample(
        cluster=cluster,
        namespace=namespace,
        workload=workload,
        container=container,
        current_mib=current_mib,
        p99_ws_mib=p99_ws_mib,
        max_ws_mib=max_ws_mib,
        vpa_target_mib=vpa_target_mib,
        vpa_upper_mib=vpa_upper_mib,
        vpa_days=vpa_days,
        limit_mib=limit_mib,
        oom_14d=oom_14d,
        instances=instances,
        observed_days=observed_days,
    )


class MemoryParsingAndQuantizationTests(unittest.TestCase):
    """Verify Kubernetes memory parsing and 8/16/32/64 MiB step quantization."""

    def test_parse_k8s_memory_bytes(self) -> None:
        self.assertEqual(rb.parse_k8s_memory_bytes("64Mi"), 64 * rb.MIB)
        self.assertEqual(rb.parse_k8s_memory_bytes('"1.5Gi"'), int(1.5 * rb.GIB))
        self.assertEqual(rb.parse_k8s_memory_bytes("256Ki"), 256 * 1024)
        self.assertEqual(rb.parse_k8s_memory_bytes("500M"), 500 * 1000**2)
        with self.assertRaises(ValueError):
            rb.parse_k8s_memory_bytes("{{ .Values.mem }}")

    def test_quantize_mib_brackets_and_floor(self) -> None:
        self.assertEqual(rb.quantize_mib(0.5), 16)
        self.assertEqual(rb.quantize_mib(10.0), 16)
        self.assertEqual(rb.quantize_mib(24.1), 32)
        self.assertEqual(rb.quantize_mib(127.0), 128)
        self.assertEqual(rb.quantize_mib(129.0), 144)
        self.assertEqual(rb.quantize_mib(513.0), 544)
        self.assertEqual(rb.quantize_mib(1025.0), 1088)


class RecommendationLogicTests(unittest.TestCase):
    """Verify >15% drift, VPA warmup, OOM freeze, limit guard, zero-telemetry guard, and quantization impact."""

    def test_pure_relative_drift_without_mib_floor(self) -> None:
        small_trigger = rb.compute_recommendation(make_sample(current_mib=16, p99_ws_mib=18.0))
        self.assertEqual(small_trigger.proposed_mib, 24)
        self.assertAlmostEqual(small_trigger.rel_drift, 0.50)
        self.assertTrue(small_trigger.drifted)

        no_trigger = rb.compute_recommendation(make_sample(current_mib=64, p99_ws_mib=54.0))
        self.assertEqual(no_trigger.proposed_mib, 72)
        self.assertAlmostEqual(no_trigger.rel_drift, 0.125)
        self.assertFalse(no_trigger.drifted)

    def test_vpa_warmup_gate(self) -> None:
        warmup = rb.compute_recommendation(
            make_sample(current_mib=128, p99_ws_mib=60.0, vpa_target_mib=300.0, vpa_days=6)
        )
        self.assertFalse(warmup.vpa_used)
        self.assertEqual(warmup.proposed_mib, 80)

        mature = rb.compute_recommendation(
            make_sample(current_mib=128, p99_ws_mib=60.0, vpa_target_mib=300.0, vpa_days=7)
        )
        self.assertTrue(mature.vpa_used)
        self.assertEqual(mature.proposed_mib, 304)
        self.assertTrue(mature.drifted)

    def test_oom_downward_freeze_and_limit_guard(self) -> None:
        oom = rb.compute_recommendation(
            make_sample(current_mib=256, p99_ws_mib=80.0, vpa_upper_mib=380.0, vpa_days=10, oom_14d=True)
        )
        self.assertTrue(oom.oom_frozen)
        self.assertGreaterEqual(oom.proposed_mib, 384)
        self.assertTrue(oom.drifted)

        tight = rb.compute_recommendation(make_sample(current_mib=128, p99_ws_mib=400.0, limit_mib=300))
        self.assertTrue(tight.limit_tight)
        self.assertLessEqual(tight.proposed_mib, int(300 * 0.90))
        self.assertEqual(tight.proposed_mib, 256)

    def test_zero_telemetry_guard(self) -> None:
        rec = rb.compute_recommendation(make_sample(current_mib=512, p99_ws_mib=0.0, vpa_target_mib=0.0, oom_14d=False))
        self.assertFalse(rec.has_telemetry)
        self.assertFalse(rec.drifted)
        self.assertFalse(rec.raw_drifted)
        self.assertEqual(rec.proposed_mib, 512)
        self.assertEqual(rec.quantization_effect, "none")

    def test_quantization_impact_classification_and_summary(self) -> None:
        # 1. skipped_floor_16mi: current=16Mi, p99=8Mi -> raw_target=10Mi (-37.5%), proposed=16Mi (0%)
        s_floor = make_sample(workload="floor-app", current_mib=16, p99_ws_mib=8.0)
        r_floor = rb.compute_recommendation(s_floor)
        self.assertTrue(r_floor.raw_drifted)
        self.assertFalse(r_floor.drifted)
        self.assertEqual(r_floor.raw_direction, "downsize")
        self.assertEqual(r_floor.quantization_effect, "skipped_floor_16mi")

        # 2. skipped_rounded_to_current: current=32Mi, p99=20.8Mi -> raw_target=26Mi (-18.75%), proposed=32Mi (0%)
        s_round = make_sample(workload="round-app", current_mib=32, p99_ws_mib=20.8)
        r_round = rb.compute_recommendation(s_round)
        self.assertTrue(r_round.raw_drifted)
        self.assertFalse(r_round.drifted)
        self.assertEqual(r_round.proposed_mib, 32)
        self.assertEqual(r_round.quantization_effect, "skipped_rounded_to_current")

        # 3. skipped_attenuated_below_threshold: current=64Mi, p99=40Mi -> raw_target=50Mi (-21.9%), proposed=56Mi (-12.5%)
        s_atten = make_sample(workload="atten-app", current_mib=64, p99_ws_mib=40.0)
        r_atten = rb.compute_recommendation(s_atten)
        self.assertTrue(r_atten.raw_drifted)
        self.assertFalse(r_atten.drifted)
        self.assertEqual(r_atten.proposed_mib, 56)
        self.assertEqual(r_atten.quantization_effect, "skipped_attenuated_below_threshold")

        # 4. skipped_limit_step_down: current=80Mi, limit=104Mi (90%=93.6Mi), p99=74Mi -> raw_target=92.5Mi (+15.6%)
        #    quantize_mib(92.5)=96 > 93.6 -> quantize_down_mib(93.6)=88Mi (+10.0% <= 15%)
        s_lim = make_sample(workload="limit-app", current_mib=80, limit_mib=104, p99_ws_mib=74.0)
        r_lim = rb.compute_recommendation(s_lim)
        self.assertTrue(r_lim.raw_drifted)
        self.assertFalse(r_lim.drifted)
        self.assertTrue(r_lim.limit_tight)
        self.assertEqual(r_lim.proposed_mib, 88)
        self.assertEqual(r_lim.raw_direction, "upsize")
        self.assertEqual(r_lim.quantization_effect, "skipped_limit_step_down")

        # 5. promoted_above_threshold: current=64Mi, p99=58Mi -> raw_target=72.5Mi (+13.3%), proposed=80Mi (+25.0%)
        s_prom = make_sample(workload="prom-app", current_mib=64, p99_ws_mib=58.0)
        r_prom = rb.compute_recommendation(s_prom)
        self.assertFalse(r_prom.raw_drifted)
        self.assertTrue(r_prom.drifted)
        self.assertEqual(r_prom.proposed_mib, 80)
        self.assertEqual(r_prom.quantization_effect, "promoted_above_threshold")

        # 6. zero telemetry ignored from evaluated_count
        s_zero = make_sample(workload="zero-app", current_mib=64, p99_ws_mib=0.0)
        r_zero = rb.compute_recommendation(s_zero)

        recs_by_key = {
            (r.sample.cluster, r.sample.namespace, r.sample.workload, r.sample.container): r
            for r in (r_floor, r_round, r_atten, r_lim, r_prom, r_zero)
        }
        mapped_keys = {
            ("kube-platform", "monitoring", "floor-app", "app"),
            ("kube-platform", "monitoring", "prom-app", "app"),
        }

        impact = rb.summarize_quantization_impact(recs_by_key, mapped_keys)
        self.assertEqual(impact.evaluated_count, 5)
        self.assertEqual(impact.no_telemetry_count, 1)
        self.assertEqual(impact.raw_drifted_count, 4)
        self.assertEqual(impact.quantized_drifted_count, 1)
        self.assertEqual(impact.skipped_mapped_count, 1)
        self.assertEqual(impact.skipped_unmapped_count, 3)
        self.assertEqual(impact.skipped_by_kind["skipped_floor_16mi"], 1)
        self.assertEqual(impact.skipped_by_kind["skipped_rounded_to_current"], 1)
        self.assertEqual(impact.skipped_by_kind["skipped_attenuated_below_threshold"], 1)
        self.assertEqual(impact.skipped_by_kind["skipped_limit_step_down"], 1)
        self.assertEqual(impact.skipped_by_direction["downsize"], 3)
        self.assertEqual(impact.skipped_by_direction["upsize"], 1)
        self.assertEqual(impact.skipped_by_bracket["<128Mi (8Mi)"], 4)
        self.assertEqual(impact.promoted_count, 1)
        self.assertEqual(impact.promoted_mapped_count, 1)
        self.assertEqual(impact.promoted_unmapped_count, 0)

        log_line = rb.format_quantization_log_line(impact)
        self.assertIn("skipped_total=4", log_line)
        self.assertIn("floor_16mi=1", log_line)
        self.assertIn("promoted=1", log_line)

        # QuantizationImpact must not leak into smart-close state/fingerprint.
        state_a, fp_a = rb.build_state_and_fingerprint([], [])
        pr_body, _ = rb.format_pr_body(
            run_date="2026-12-26",
            edits=[],
            unmapped_drifted=[],
            node_entries=[],
            pool_entries=[],
            fingerprint=fp_a,
            state=state_a,
            quantization_impact=impact,
        )
        self.assertEqual(state_a, {})
        self.assertIn("### Quantization Impact (vs Raw >15% Drift)", pr_body)
        self.assertIn("Quantization-affected containers (4 skipped, 1 promoted)", pr_body)
        self.assertIn("`monitoring/floor-app`", pr_body)
        self.assertIn("`monitoring/limit-app`", pr_body)
        self.assertIn("`monitoring/prom-app`", pr_body)


class CapacityAndSmartCloseTests(unittest.TestCase):
    """Verify unconstrained 85% RAM warning calculation and smart-close suppression rules."""

    def test_capacity_summary_and_over_85_banner(self) -> None:
        node_alloc = {("kube-internal", "worker-1"): 4096 * rb.MIB}
        node_pool = {("kube-internal", "worker-1"): "default"}
        samples = [
            make_sample(
                cluster="kube-internal",
                namespace="apps",
                workload="db",
                container="postgres",
                current_mib=2048,
                instances=(("db-0", "worker-1", 2048 * rb.MIB),),
            ),
            make_sample(
                cluster="kube-internal",
                namespace="apps",
                workload="api",
                container="api",
                current_mib=512,
                instances=(("api-0", "worker-1", 512 * rb.MIB),),
            ),
        ]
        # Raising db to 3200 MiB gives 3712 / 4096 = 90.625% (> 85%).
        node_entries, pool_entries = rb.compute_capacity_summary(
            node_alloc,
            node_pool,
            samples,
            {("kube-internal", "apps", "db", "postgres"): 3200},
        )
        self.assertEqual(len(node_entries), 1)
        self.assertAlmostEqual(node_entries[0].projected_pct, 90.625)
        expected_extra = int(__import__("math").ceil((3712 * rb.MIB / 0.75 - 4096 * rb.MIB) / rb.MIB))
        self.assertEqual(node_entries[0].extra_ram_for_75_mib, expected_extra)

        body, over_budget = rb.format_pr_body(
            run_date="2026-12-26",
            edits=[],
            unmapped_drifted=[],
            node_entries=node_entries,
            pool_entries=pool_entries,
            fingerprint="sha256:0000",
            state={},
        )
        self.assertEqual(len(over_budget), 2)
        self.assertTrue(body.startswith("> [!WARNING]"))
        self.assertIn(f"+{expected_extra} MiB", body)

    def test_smart_close_suppression_and_retrigger(self) -> None:
        edits = [
            rb.PlannedFileEdit(
                entry_id="harbor/core",
                path="kubernetes/components/harbor/clusters/kube-platform/release/values.yaml",
                anchor={"path": ["core", "resources", "requests", "memory"]},
                current_file_mib=128,
                proposed_mib=256,
                rel_drift=1.0,
                summary_clusters="kube-platform",
                namespace="harbor",
                workload="harbor-core",
                container="core",
                p99_ws_mib=180.0,
                vpa_target_mib=256.0,
                oom_14d=False,
                limit_tight=False,
            )
        ]
        state, fp = rb.build_state_and_fingerprint(edits, [])
        prev_body = (
            f"<!-- rightsizing-fingerprint: {fp} -->\n"
            f"<!-- rightsizing-state: {json.dumps(state, sort_keys=True, separators=(',', ':'))} -->\n"
        )

        # Within <= 15% of closed PR proposal -> stay silent
        minor_shift = {
            "kubernetes/components/harbor/clusters/kube-platform/release/values.yaml#harbor/core": {"proposed_mib": 288, "oom": False}
        }
        reopen, _ = rb.should_reopen_after_close(minor_shift, prev_body)
        self.assertFalse(reopen)

        # > 15% shift -> reopen
        big_shift = {
            "kubernetes/components/harbor/clusters/kube-platform/release/values.yaml#harbor/core": {"proposed_mib": 320, "oom": False}
        }
        reopen, reason = rb.should_reopen_after_close(big_shift, prev_body)
        self.assertTrue(reopen)
        self.assertIn(">15%", reason)

        # New OOMKill -> reopen
        new_oom = {
            "kubernetes/components/harbor/clusters/kube-platform/release/values.yaml#harbor/core": {"proposed_mib": 256, "oom": True}
        }
        reopen, reason = rb.should_reopen_after_close(new_oom, prev_body)
        self.assertTrue(reopen)
        self.assertIn("OOMKill", reason)

        # New drifted workload -> reopen
        new_item = {
            **state,
            "kubernetes/components/forgejo/clusters/kube-platform/values.yaml#forgejo": {"proposed_mib": 512, "oom": False},
        }
        reopen, reason = rb.should_reopen_after_close(new_item, prev_body)
        self.assertTrue(reopen)
        self.assertIn("new drifted item", reason)


class YamlAnchorAndRepoRegistryTests(unittest.TestCase):
    """Verify comment/quote/Go-template preservation and resolve every anchor in workloads.json against live repo files."""

    def test_patch_preserves_comments_quotes_and_go_templates(self) -> None:
        sample_yaml = (
            "---\n"
            "kind: ConfigMap\n"
            "metadata:\n"
            "  name: cfg\n"
            "---\n"
            "kind: Values\n"
            "metadata:\n"
            "  name: test\n"
            "spec:\n"
            "  values: |\n"
            "    # header comment\n"
            "    worker:\n"
            "      replicas: {{ .Values.replicas }}\n"
            "      resources:\n"
            "        requests:\n"
            "          memory: '128Mi' # keep comment\n"
        )
        anchor = {
            "doc_match": {"kind": "Values", "name": "test"},
            "path": ["spec", "|values", "worker", "resources", "requests", "memory"],
        }
        updated, line_idx, old_scalar = rb.patch_yaml_anchor(sample_yaml, anchor, "256Mi")
        self.assertEqual(old_scalar, "128Mi")
        self.assertIn("memory: '256Mi' # keep comment", updated.splitlines()[line_idx])
        self.assertIn("replicas: {{ .Values.replicas }}", updated)

    def test_all_workloads_json_anchors_resolve_and_patch(self) -> None:
        workloads_path = APP_DIR / "workloads.json"
        cfg = json.loads(workloads_path.read_text(encoding="utf-8"))
        entries = cfg.get("workloads") or []
        self.assertGreater(len(entries), 0)

        seen_ids: set[str] = set()
        for entry in entries:
            eid = entry["id"]
            self.assertNotIn(eid, seen_ids, f"Duplicate workload id: {eid}")
            seen_ids.add(eid)
            self.assertGreater(len(entry["targets"]), 0, f"{eid} has empty targets")
            self.assertGreater(len(entry["paths"]), 0, f"{eid} has empty paths")

            anchor = entry["anchor"]
            for rel_path in entry["paths"]:
                file_path = REPO_ROOT / rel_path
                self.assertTrue(file_path.is_file(), f"Missing target file for {eid}: {rel_path}")
                content = file_path.read_text(encoding="utf-8")
                with self.subTest(entry=eid, path=rel_path):
                    _line_idx, scalar = rb.resolve_yaml_anchor(content, anchor)
                    cur_bytes = rb.parse_k8s_memory_bytes(scalar)
                    self.assertGreater(cur_bytes, 0)
                    new_scalar = rb.format_mib(max(16, int(round(cur_bytes / rb.MIB)) + 8))
                    patched, _idx2, old_scalar = rb.patch_yaml_anchor(content, anchor, new_scalar)
                    self.assertEqual(old_scalar, scalar)
                    _idx3, verify_scalar = rb.resolve_yaml_anchor(patched, anchor)
                    self.assertEqual(verify_scalar, new_scalar)


class CustomProfileTests(unittest.TestCase):
    """Verify per-namespace 30d evaluation profiles, RSS/no-VPA mode, and 21d downsize warmup gate."""

    def test_parse_namespace_profiles_and_labels(self) -> None:
        profiles = rb.parse_namespace_profiles(
            {
                "palworld": {
                    "window": "30d",
                    "metric": "working_set",
                    "stat": "max",
                    "use_vpa": True,
                    "min_downsize_days": 21,
                },
                "downloads": {
                    "window": "30d",
                    "metric": "rss",
                    "stat": "max",
                    "use_vpa": False,
                    "min_downsize_days": 21,
                },
            }
        )
        self.assertEqual(rb.profile_label(rb.DEFAULT_PROFILE), "")
        self.assertEqual(rb.profile_label(profiles["palworld"]), "30d-max-ws")
        self.assertEqual(rb.profile_label(profiles["downloads"]), "30d-max-rss")
        self.assertFalse(profiles["downloads"].use_vpa)
        self.assertEqual(profiles["palworld"].min_downsize_days, 21)

        with self.assertRaises(ValueError):
            rb.parse_namespace_profiles({"bad": {"metric": "cache"}})
        with self.assertRaises(ValueError):
            rb.parse_namespace_profiles({"bad": {"stat": "p95"}})
        with self.assertRaises(ValueError):
            rb.parse_namespace_profiles({"bad": {"window": "forever"}})

    def test_downloads_profile_ignores_vpa_and_gates_downsize_until_21d(self) -> None:
        profile = rb.EvalProfile(window="30d", metric="rss", stat="max", use_vpa=False, min_downsize_days=21)
        early = make_sample(
            cluster="kube-dmz",
            namespace="downloads",
            workload="qbittorrent",
            container="qbittorrent",
            current_mib=256,
            p99_ws_mib=120.0,
            vpa_target_mib=1024.0,
            vpa_days=14,
            observed_days=5,
        )
        rec_early = rb.compute_recommendation(early, profile=profile)
        self.assertFalse(rec_early.vpa_used)
        self.assertTrue(rec_early.downsize_warmup)
        self.assertFalse(rec_early.drifted)
        self.assertEqual(rec_early.proposed_mib, 256)
        self.assertEqual(rec_early.profile_tag, "30d-max-rss")

        mature = make_sample(
            cluster="kube-dmz",
            namespace="downloads",
            workload="qbittorrent",
            container="qbittorrent",
            current_mib=256,
            p99_ws_mib=120.0,
            vpa_target_mib=1024.0,
            vpa_days=14,
            observed_days=21,
        )
        rec_mature = rb.compute_recommendation(mature, profile=profile)
        self.assertFalse(rec_mature.vpa_used)
        self.assertFalse(rec_mature.downsize_warmup)
        self.assertTrue(rec_mature.drifted)
        self.assertLess(rec_mature.proposed_mib, 256)

    def test_palworld_profile_upsizes_immediately_despite_short_window(self) -> None:
        profile = rb.EvalProfile(window="30d", metric="working_set", stat="max", use_vpa=True, min_downsize_days=21)
        upsize = make_sample(
            cluster="kube-oci",
            namespace="palworld",
            workload="palworld",
            container="palworld",
            current_mib=256,
            p99_ws_mib=400.0,
            observed_days=5,
        )
        rec_up = rb.compute_recommendation(upsize, profile=profile)
        self.assertFalse(rec_up.downsize_warmup)
        self.assertTrue(rec_up.drifted)
        self.assertGreater(rec_up.proposed_mib, 256)
        self.assertEqual(rec_up.profile_tag, "30d-max-ws")

        downsize_early = make_sample(
            cluster="kube-oci",
            namespace="palworld",
            workload="palworld",
            container="palworld",
            current_mib=4096,
            p99_ws_mib=1384.0,
            vpa_target_mib=1500.0,
            vpa_days=14,
            observed_days=5,
        )
        rec_hold = rb.compute_recommendation(downsize_early, profile=profile)
        self.assertTrue(rec_hold.downsize_warmup)
        self.assertFalse(rec_hold.drifted)
        self.assertEqual(rec_hold.proposed_mib, 4096)


class _FakeForgejo:
    """In-memory Forgejo REST client mock for PullRequestLifecycleTests."""

    def __init__(self, *, main_sha: str, main_files: dict[str, str]) -> None:
        self.main_sha = main_sha
        self.branch_shas: dict[str, str] = {"main": main_sha}
        self.files: dict[tuple[str, str], tuple[str, str]] = {
            ("main", p): (txt, f"main-sha-{i}") for i, (p, txt) in enumerate(sorted(main_files.items()), start=1)
        }
        self.open_prs: list[dict[str, Any]] = []
        self.closed_prs: list[dict[str, Any]] = []
        self.comments: list[tuple[int, str]] = []
        self.pr_files: dict[int, list[str]] = {}
        self.rebase_error: rb.ForgejoHTTPError | None = None
        self.rebased_prs: list[int] = []
        self.deleted_branches: list[str] = []
        self.notifications: list[tuple[str, str, str | None, bool]] = []
        self._next_pr_num = 1
        self._commit_seq = 1

    def notify(self, title: str, msg: str, url: str | None, warn: bool) -> None:
        self.notifications.append((title, msg, url, warn))

    def get_branch_head_sha(self, owner: str, repo: str, branch: str) -> str:
        return self.branch_shas.get(branch, "")

    def get_file(self, owner: str, repo: str, path: str, ref: str, *, allow_404: bool = False) -> tuple[str, str] | None:
        if (ref, path) in self.files:
            return self.files[(ref, path)]
        if allow_404:
            return None
        raise rb.ForgejoHTTPError(404, f"missing {ref}:{path}")

    def list_pr_files(self, owner: str, repo: str, pr_number: int) -> list[str]:
        return list(self.pr_files.get(pr_number, []))

    def update_pr_rebase(self, owner: str, repo: str, pr_number: int) -> None:
        if self.rebase_error is not None:
            raise self.rebase_error
        self.rebased_prs.append(pr_number)
        for pr in self.open_prs:
            if int(pr["number"]) == pr_number:
                pr["base"]["sha"] = self.main_sha
                pr["mergeable"] = True

    def comment_issue(self, owner: str, repo: str, pr_number: int, body: str) -> None:
        self.comments.append((pr_number, body))

    def close_pr(self, owner: str, repo: str, pr_number: int, *, body: str | None = None) -> None:
        for i, pr in enumerate(self.open_prs):
            if int(pr["number"]) == pr_number:
                closed = dict(pr)
                closed["state"] = "closed"
                if body is not None:
                    closed["body"] = body
                self.open_prs.pop(i)
                self.closed_prs.insert(0, closed)
                return

    def delete_branch(self, owner: str, repo: str, branch: str) -> None:
        self.deleted_branches.append(branch)
        self.branch_shas.pop(branch, None)
        for ref, path in [k for k in self.files if k[0] == branch]:
            del self.files[(ref, path)]

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        allow_404: bool = False,
    ) -> Any:
        if method == "GET" and "/pulls?state=open" in path:
            return list(self.open_prs)
        if method == "GET" and "/pulls?state=closed" in path:
            return list(self.closed_prs)
        if method == "POST" and path.endswith("/contents"):
            assert payload is not None
            new_branch = payload.get("new_branch")
            target_branch = str(new_branch or payload["branch"])
            if new_branch:
                base_branch = str(payload["branch"])
                self.branch_shas[target_branch] = f"branch-head-{self._commit_seq}"
                for (ref, fpath), entry in list(self.files.items()):
                    if ref == base_branch:
                        self.files[(target_branch, fpath)] = entry
            for op in payload["files"]:
                fpath = op["path"]
                action = op["operation"]
                if action == "delete":
                    self.files.pop((target_branch, fpath), None)
                else:
                    content = base64.b64decode(op["content"]).decode("utf-8")
                    self._commit_seq += 1
                    self.files[(target_branch, fpath)] = (content, f"sha-{self._commit_seq}")
            return {"commit": {"sha": f"commit-{self._commit_seq}"}}
        if method == "PATCH" and "/pulls/" in path:
            assert payload is not None
            pr_num = int(path.rsplit("/", 1)[-1])
            for pr in self.open_prs:
                if int(pr["number"]) == pr_num:
                    pr["title"] = payload.get("title", pr.get("title"))
                    pr["body"] = payload.get("body", pr.get("body"))
                    return pr
        if method == "POST" and path.endswith("/pulls"):
            assert payload is not None
            num = self._next_pr_num
            self._next_pr_num += 1
            pr = {
                "number": num,
                "state": "open",
                "merged": False,
                "mergeable": True,
                "title": payload["title"],
                "body": payload["body"],
                "head": {"ref": payload["head"]},
                "base": {"ref": payload["base"], "sha": self.main_sha},
                "html_url": f"https://forgejo.example/homelab/homelab/pulls/{num}",
            }
            self.open_prs.append(pr)
            return pr
        raise AssertionError(f"Unexpected Forgejo request: {method} {path}")


class PullRequestLifecycleTests(unittest.TestCase):
    """Verify sync_pull_request rebase, conflict recreation, stale file revert, and smart-close behavior."""

    @staticmethod
    def _yaml_doc(mem: str) -> str:
        return f"resources:\n  requests:\n    memory: {mem}\n"

    @staticmethod
    def _make_edit(path: str, cur_mib: int, prop_mib: int) -> rb.PlannedFileEdit:
        return rb.PlannedFileEdit(
            entry_id=f"id-{path}",
            path=path,
            anchor={"path": ["resources", "requests", "memory"]},
            current_file_mib=cur_mib,
            proposed_mib=prop_mib,
            rel_drift=abs(prop_mib - cur_mib) / float(cur_mib),
            summary_clusters="kube-platform",
            namespace="apps",
            workload="app",
            container="app",
            p99_ws_mib=float(prop_mib) / 1.25,
            vpa_target_mib=0.0,
            oom_14d=False,
            limit_tight=False,
        )

    @staticmethod
    def _body(fp: str, state: dict[str, Any]) -> str:
        return (
            f"summary\n\n"
            f"<!-- rightsizing-fingerprint: {fp} -->\n"
            f"<!-- rightsizing-state: {json.dumps(state, sort_keys=True, separators=(',', ':'))} -->\n"
        )

    def test_unchanged_open_pr_skips_update(self) -> None:
        main_files = {"apps/a.yaml": self._yaml_doc("128Mi")}
        fj = _FakeForgejo(main_sha="sha-main-1", main_files=main_files)
        state = {"id-apps/a.yaml": {"proposed_mib": 256, "oom": False}}
        body = self._body("sha256:1111", state)
        fj.open_prs.append(
            {
                "number": 1,
                "state": "open",
                "merged": False,
                "mergeable": True,
                "head": {"ref": "rightsizing/weekly"},
                "base": {"ref": "main", "sha": "sha-main-1"},
                "body": body,
            }
        )
        res = rb.sync_pull_request(
            forgejo=fj,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[self._make_edit("apps/a.yaml", 128, 256)],
            main_cache={k: (v, "main-sha-1") for k, v in main_files.items()},
            state=state,
            fingerprint="sha256:1111",
            pr_body=body,
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj.notify,
        )
        self.assertEqual(res, "unchanged")
        self.assertEqual(fj.notifications, [])
        self.assertEqual(fj.rebased_prs, [])

    def test_rebased_and_updated_reverts_stale_file(self) -> None:
        main_files = {
            "apps/a.yaml": self._yaml_doc("128Mi"),
            "apps/stale.yaml": self._yaml_doc("128Mi"),
        }
        fj = _FakeForgejo(main_sha="sha-main-2", main_files=main_files)
        fj.files[("rightsizing/weekly", "apps/a.yaml")] = (self._yaml_doc("192Mi"), "br-sha-1")
        fj.files[("rightsizing/weekly", "apps/stale.yaml")] = (self._yaml_doc("256Mi"), "br-sha-2")
        fj.branch_shas["rightsizing/weekly"] = "br-head-1"
        fj.pr_files[1] = ["apps/a.yaml", "apps/stale.yaml"]
        fj.open_prs.append(
            {
                "number": 1,
                "state": "open",
                "merged": False,
                "mergeable": True,
                "head": {"ref": "rightsizing/weekly"},
                "base": {"ref": "main", "sha": "sha-main-1"},
                "body": self._body("sha256:1111", {"id-apps/a.yaml": {"proposed_mib": 192, "oom": False}}),
                "html_url": "https://forgejo.example/homelab/homelab/pulls/1",
            }
        )
        state2 = {"id-apps/a.yaml": {"proposed_mib": 256, "oom": False}}
        res = rb.sync_pull_request(
            forgejo=fj,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[self._make_edit("apps/a.yaml", 128, 256)],
            main_cache={p: fj.files[("main", p)] for p in main_files},
            state=state2,
            fingerprint="sha256:2222",
            pr_body=self._body("sha256:2222", state2),
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj.notify,
        )
        self.assertEqual(res, "rebased_and_updated")
        self.assertEqual(fj.rebased_prs, [1])
        self.assertEqual(fj.files[("rightsizing/weekly", "apps/stale.yaml")][0], self._yaml_doc("128Mi"))
        self.assertEqual(fj.files[("rightsizing/weekly", "apps/a.yaml")][0], self._yaml_doc("256Mi"))
        self.assertEqual(len(fj.notifications), 1)
        self.assertIn("Rebased and updated", fj.notifications[0][0])

    def test_rebase_conflict_closes_superseded_and_recreates_pr(self) -> None:
        main_files = {"apps/a.yaml": self._yaml_doc("128Mi")}
        fj = _FakeForgejo(main_sha="sha-main-2", main_files=main_files)
        fj.rebase_error = rb.ForgejoHTTPError(409, "conflict")
        fj._next_pr_num = 2
        fj.open_prs.append(
            {
                "number": 1,
                "state": "open",
                "merged": False,
                "mergeable": False,
                "head": {"ref": "rightsizing/weekly"},
                "base": {"ref": "main", "sha": "sha-main-1"},
                "body": self._body("sha256:1111", {"id-apps/a.yaml": {"proposed_mib": 192, "oom": False}}),
            }
        )
        state2 = {"id-apps/a.yaml": {"proposed_mib": 256, "oom": False}}
        res = rb.sync_pull_request(
            forgejo=fj,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[self._make_edit("apps/a.yaml", 128, 256)],
            main_cache={p: fj.files[("main", p)] for p in main_files},
            state=state2,
            fingerprint="sha256:2222",
            pr_body=self._body("sha256:2222", state2),
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj.notify,
        )
        self.assertEqual(res, "recreated")
        self.assertIn("rightsizing/weekly", fj.deleted_branches)
        self.assertEqual(len(fj.closed_prs), 1)
        self.assertEqual(fj.closed_prs[0]["number"], 1)
        self.assertIn(rb.SUPERSEDED_MARKER, fj.closed_prs[0]["body"])
        self.assertEqual(len(fj.open_prs), 1)
        self.assertEqual(fj.open_prs[0]["number"], 2)
        self.assertIn("Recreated", fj.notifications[0][0])

    def test_smart_close_ignores_superseded_pr_and_suppresses_human_closed_pr(self) -> None:
        main_files = {"apps/a.yaml": self._yaml_doc("128Mi")}
        state = {"id-apps/a.yaml": {"proposed_mib": 256, "oom": False}}
        body = self._body("sha256:1111", state)

        # Superseded PRs closed by failed rebase must not suppress opening a new PR.
        fj_sup = _FakeForgejo(main_sha="sha-main-2", main_files=main_files)
        fj_sup.closed_prs.append(
            {
                "number": 1,
                "state": "closed",
                "merged": False,
                "head": {"ref": "rightsizing/weekly"},
                "body": f"{body}{rb.SUPERSEDED_MARKER}\n",
            }
        )
        res_open = rb.sync_pull_request(
            forgejo=fj_sup,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[self._make_edit("apps/a.yaml", 128, 256)],
            main_cache={p: fj_sup.files[("main", p)] for p in main_files},
            state=state,
            fingerprint="sha256:1111",
            pr_body=body,
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj_sup.notify,
        )
        self.assertEqual(res_open, "opened")

        # Human-closed PR (no SUPERSEDED_MARKER) still suppresses within <=15% drift.
        fj_human = _FakeForgejo(main_sha="sha-main-2", main_files=main_files)
        fj_human.closed_prs.append(
            {
                "number": 2,
                "state": "closed",
                "merged": False,
                "head": {"ref": "rightsizing/weekly"},
                "body": body,
            }
        )
        res_suppressed = rb.sync_pull_request(
            forgejo=fj_human,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[self._make_edit("apps/a.yaml", 128, 256)],
            main_cache={p: fj_human.files[("main", p)] for p in main_files},
            state=state,
            fingerprint="sha256:1111",
            pr_body=body,
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj_human.notify,
        )
        self.assertEqual(res_suppressed, "smart_close_suppressed")
        self.assertEqual(fj_human.open_prs, [])

    def test_empty_plan_closes_obsolete_open_pr_and_deletes_branch(self) -> None:
        main_files = {"apps/a.yaml": self._yaml_doc("128Mi")}
        fj = _FakeForgejo(main_sha="sha-main-1", main_files=main_files)
        fj.open_prs.append(
            {
                "number": 3,
                "state": "open",
                "merged": False,
                "mergeable": True,
                "head": {"ref": "rightsizing/weekly"},
                "base": {"ref": "main", "sha": "sha-main-1"},
                "body": self._body("sha256:1111", {}),
            }
        )
        res = rb.sync_pull_request(
            forgejo=fj,
            owner="homelab",
            repo="homelab",
            base_branch="main",
            pr_branch="rightsizing/weekly",
            forgejo_email="bot@example.com",
            run_date="2026-12-26",
            planned_edits=[],
            main_cache={p: fj.files[("main", p)] for p in main_files},
            state={},
            fingerprint="sha256:0000",
            pr_body="",
            over_budget=[],
            drift_threshold=0.15,
            unmapped_count=0,
            notify_fn=fj.notify,
        )
        self.assertEqual(res, "closed_obsolete")
        self.assertIn("rightsizing/weekly", fj.deleted_branches)
        self.assertEqual(len(fj.closed_prs), 1)
        self.assertIn(rb.SUPERSEDED_MARKER, fj.closed_prs[0]["body"])


if __name__ == "__main__":
    unittest.main()
