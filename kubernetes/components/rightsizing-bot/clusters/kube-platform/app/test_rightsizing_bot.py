#!/usr/bin/env python3
"""Unit tests for rightsizing_bot recommendation logic, quantization telemetry, YAML patching, and workloads.json anchors."""

from __future__ import annotations

import json
from pathlib import Path
import sys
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


if __name__ == "__main__":
    unittest.main()
