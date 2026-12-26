#!/usr/bin/env python3
"""Weekly memory right-sizing recommender and Forgejo PR automation (Option A2)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import ssl
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024

QUANTITY_RE = re.compile(r"^\s*['\"]?([0-9]+(?:\.[0-9]+)?)(Ki|Mi|Gi|Ti|K|M|G|T)?['\"]?\s*$")
LINE_KV_RE = re.compile(r"^(\s*)([A-Za-z0-9_.\"-]+)\s*:\s*(.*)$")
DOC_SEP_RE = re.compile(r"^---\s*(?:#.*)?$")
META_RE = re.compile(r"^<!--\s*rightsizing-fingerprint:\s*(sha256:[0-9a-f]+)\s*-->$", re.MULTILINE)
STATE_RE = re.compile(r"^<!--\s*rightsizing-state:\s*(\{.*\})\s*-->$", re.MULTILINE)
SUPERSEDED_MARKER = "<!-- rightsizing-superseded -->"


@dataclass(frozen=True)
class EvalProfile:
    """Per-namespace memory telemetry evaluation policy."""

    window: str = "14d"
    metric: str = "working_set"
    stat: str = "p99"
    use_vpa: bool = True
    min_downsize_days: int = 0


DEFAULT_PROFILE = EvalProfile()


@dataclass(frozen=True)
class ClusterEndpoint:
    """VictoriaMetrics query endpoint configuration for one cluster."""

    name: str
    base_url: str
    mtls: bool = False


@dataclass(frozen=True)
class WorkloadSample:
    """Aggregated usage, requests, limits, VPA, and OOM state for one container."""

    cluster: str
    namespace: str
    workload: str
    container: str
    current_mib: int
    p99_ws_mib: float
    max_ws_mib: float
    vpa_target_mib: float
    vpa_upper_mib: float
    vpa_days: int
    limit_mib: int
    oom_14d: bool
    instances: tuple[tuple[str, str, int], ...]  # (pod, node, current_bytes)
    observed_days: int = 0


@dataclass(frozen=True)
class Recommendation:
    """Computed memory request recommendation and capacity delta for one container."""

    sample: WorkloadSample
    desired_raw_mib: float
    proposed_mib: int
    rel_drift: float
    drifted: bool
    oom_frozen: bool
    limit_tight: bool
    vpa_used: bool
    has_telemetry: bool = True
    raw_target_mib: float = 0.0
    raw_rel_drift: float = 0.0
    raw_drifted: bool = False
    raw_direction: str = "same"
    quantization_effect: str = "none"
    downsize_warmup: bool = False
    profile_tag: str = ""


SKIPPED_EFFECT_LABELS = {
    "skipped_floor_16mi": "floor-16Mi",
    "skipped_rounded_to_current": "rounded-to-current",
    "skipped_attenuated_below_threshold": "attenuated-<15%",
    "skipped_limit_step_down": "limit-step-down",
}
PROMOTED_EFFECT_LABEL = "promoted->15%"
BRACKET_ORDER = ("<128Mi (8Mi)", "128-512Mi (16Mi)", "512Mi-1Gi (32Mi)", ">=1Gi (64Mi)")


@dataclass(frozen=True)
class QuantizationImpact:
    """Summary of containers whose >15% drift classification changed under step quantization."""

    evaluated_count: int
    no_telemetry_count: int
    raw_drifted_count: int
    quantized_drifted_count: int
    skipped_by_kind: dict[str, int]
    skipped_by_direction: dict[str, int]
    skipped_by_bracket: dict[str, int]
    skipped_mapped_count: int
    skipped_unmapped_count: int
    promoted_count: int
    promoted_mapped_count: int
    promoted_unmapped_count: int
    skipped_items: tuple[tuple[bool, Recommendation], ...]
    promoted_items: tuple[tuple[bool, Recommendation], ...]
    downsize_warmup_count: int = 0


@dataclass(frozen=True)
class PlannedFileEdit:
    """One verified anchor update to apply to a repository file."""

    entry_id: str
    path: str
    anchor: dict[str, Any]
    current_file_mib: int
    proposed_mib: int
    rel_drift: float
    summary_clusters: str
    namespace: str
    workload: str
    container: str
    p99_ws_mib: float
    vpa_target_mib: float
    oom_14d: bool
    limit_tight: bool
    profile_tag: str = ""


@dataclass(frozen=True)
class CapacityEntry:
    """Node or node-pool pre/post memory utilization summary."""

    cluster: str
    scope: str
    name: str
    allocatable_mib: int
    current_req_mib: float
    projected_req_mib: float
    current_pct: float
    projected_pct: float
    free_mib: float
    extra_ram_for_75_mib: int


def require_env(name: str, default: str | None = None) -> str:
    """Return a non-empty env var value or fallback default."""
    val = os.environ.get(name)
    if val is None or not val.strip():
        if default is not None:
            return default
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val.strip()


def read_secret_file(path: str) -> str:
    """Read trimmed secret string from mounted volume."""
    content = Path(path).read_text(encoding="utf-8").strip()
    if not content:
        raise RuntimeError(f"Secret file is empty: {path}")
    return content


def parse_k8s_memory_bytes(raw: str) -> int:
    """Convert Kubernetes memory quantity string (Ki/Mi/Gi/M/G/bytes) to integer bytes."""
    m = QUANTITY_RE.match(str(raw))
    if not m:
        raise ValueError(f"Invalid Kubernetes memory quantity: {raw!r}")
    num = float(m.group(1))
    unit = m.group(2) or ""
    factors = {
        "": 1,
        "K": 1000,
        "M": 1000**2,
        "G": 1000**3,
        "T": 1000**4,
        "Ki": 1024,
        "Mi": 1024**2,
        "Gi": 1024**3,
        "Ti": 1024**4,
    }
    return int(round(num * factors[unit]))


def format_mib(mib: int) -> str:
    """Format MiB quantity cleanly for Kubernetes manifests."""
    return f"{int(mib)}Mi"


def step_for_mib(raw_mib: float) -> int:
    """Return step size (8/16/32/64 MiB) for memory request quantization."""
    if raw_mib < 128:
        return 8
    if raw_mib < 512:
        return 16
    if raw_mib < 1024:
        return 32
    return 64


def size_bracket_for_mib(mib: float) -> str:
    """Return human-readable quantization step bracket label for a MiB value."""
    if mib < 128:
        return "<128Mi (8Mi)"
    if mib < 512:
        return "128-512Mi (16Mi)"
    if mib < 1024:
        return "512Mi-1Gi (32Mi)"
    return ">=1Gi (64Mi)"


def quantize_mib(raw_mib: float) -> int:
    """Quantize memory request upward with a 16 MiB floor."""
    clamped = max(16.0, float(raw_mib))
    step = step_for_mib(clamped)
    return int(math.ceil(clamped / step) * step)


def quantize_down_mib(raw_mib: float) -> int:
    """Quantize memory request downward without exceeding limits, floored at 16 MiB."""
    if raw_mib <= 16.0:
        return 16
    step = step_for_mib(raw_mib)
    return max(16, int(math.floor(raw_mib / step) * step))


def parse_namespace_profiles(raw: dict[str, Any] | None) -> dict[str, EvalProfile]:
    """Parse per-namespace evaluation profile overrides from workloads config."""
    profiles: dict[str, EvalProfile] = {}
    for ns, cfg in (raw or {}).items():
        if not isinstance(cfg, dict):
            continue
        metric = str(cfg.get("metric") or "working_set").strip().lower()
        stat = str(cfg.get("stat") or "p99").strip().lower()
        window = str(cfg.get("window") or "14d").strip()
        if metric not in ("working_set", "rss"):
            raise ValueError(f"Unsupported metric {metric!r} in namespace profile {ns!r}")
        if stat not in ("p99", "max"):
            raise ValueError(f"Unsupported stat {stat!r} in namespace profile {ns!r}")
        if not re.fullmatch(r"[0-9]+[dhwm]", window):
            raise ValueError(f"Invalid window {window!r} in namespace profile {ns!r}")
        profiles[str(ns)] = EvalProfile(
            window=window,
            metric=metric,
            stat=stat,
            use_vpa=bool(cfg.get("use_vpa", True)),
            min_downsize_days=int(cfg.get("min_downsize_days") or 0),
        )
    return profiles


def profile_label(profile: EvalProfile) -> str:
    """Return concise profile label for non-default evaluation policies."""
    if profile.window == "14d" and profile.metric == "working_set" and profile.stat == "p99" and profile.use_vpa:
        return ""
    metric_short = "rss" if profile.metric == "rss" else "ws"
    return f"{profile.window}-{profile.stat}-{metric_short}"


def compute_recommendation(
    sample: WorkloadSample,
    *,
    drift_threshold: float = 0.15,
    vpa_min_days: int = 7,
    profile: EvalProfile = DEFAULT_PROFILE,
) -> Recommendation:
    """Compute steady-state memory recommendation and measure raw-vs-quantized drift impact."""
    prof_tag = profile_label(profile)
    vpa_used = profile.use_vpa and sample.vpa_target_mib > 0 and sample.vpa_days >= vpa_min_days
    base_raw = max(sample.p99_ws_mib * 1.25, sample.vpa_target_mib if vpa_used else 0.0)

    # Zero-telemetry guard: avoid shrinking containers that have neither working-set/RSS nor mature VPA data.
    if base_raw <= 0.0 and not sample.oom_14d:
        return Recommendation(
            sample=sample,
            desired_raw_mib=float(sample.current_mib),
            proposed_mib=sample.current_mib,
            rel_drift=0.0,
            drifted=False,
            oom_frozen=False,
            limit_tight=False,
            vpa_used=vpa_used,
            has_telemetry=False,
            raw_target_mib=float(sample.current_mib),
            raw_rel_drift=0.0,
            raw_drifted=False,
            raw_direction="same",
            quantization_effect="none",
            downsize_warmup=False,
            profile_tag=prof_tag,
        )

    oom_frozen = False
    if sample.oom_14d and base_raw <= sample.current_mib:
        oom_frozen = True
        raw_target_mib = max(sample.current_mib * 1.25, sample.vpa_upper_mib)
    else:
        raw_target_mib = base_raw

    raw_limit_tight = False
    if sample.limit_mib > 0 and raw_target_mib > sample.limit_mib * 0.90:
        raw_limit_tight = True
        raw_capped = sample.limit_mib * 0.90
        if sample.oom_14d and raw_capped < sample.current_mib:
            raw_target_mib = float(sample.current_mib)
        else:
            raw_target_mib = raw_capped

    # Downsize warmup gate for long-window profiles: allow upsizes immediately, hold downsizes until window matures.
    if profile.min_downsize_days > 0 and sample.observed_days < profile.min_downsize_days and raw_target_mib < sample.current_mib:
        return Recommendation(
            sample=sample,
            desired_raw_mib=float(sample.current_mib),
            proposed_mib=sample.current_mib,
            rel_drift=0.0,
            drifted=False,
            oom_frozen=oom_frozen,
            limit_tight=raw_limit_tight,
            vpa_used=vpa_used,
            has_telemetry=True,
            raw_target_mib=float(raw_target_mib),
            raw_rel_drift=0.0,
            raw_drifted=False,
            raw_direction="same",
            quantization_effect="none",
            downsize_warmup=True,
            profile_tag=prof_tag,
        )

    if sample.current_mib > 0:
        raw_rel_drift = abs(raw_target_mib - sample.current_mib) / float(sample.current_mib)
    else:
        raw_rel_drift = 1.0 if raw_target_mib > 0 else 0.0
    raw_drifted = sample.current_mib > 0 and raw_rel_drift > drift_threshold
    if raw_target_mib > sample.current_mib:
        raw_direction = "upsize"
    elif raw_target_mib < sample.current_mib:
        raw_direction = "downsize"
    else:
        raw_direction = "same"

    desired_raw = max(16.0, raw_target_mib)
    if sample.oom_14d and desired_raw <= sample.current_mib:
        oom_frozen = True
        desired_raw = max(sample.current_mib * 1.25, sample.vpa_upper_mib, 16.0)

    proposed_mib = quantize_mib(desired_raw)
    if sample.oom_14d and proposed_mib < sample.current_mib:
        oom_frozen = True
        proposed_mib = max(
            sample.current_mib,
            quantize_mib(max(sample.current_mib * 1.25, sample.vpa_upper_mib)),
        )

    limit_tight = raw_limit_tight
    if sample.limit_mib > 0 and proposed_mib > sample.limit_mib * 0.90:
        limit_tight = True
        capped = min(sample.limit_mib, quantize_down_mib(sample.limit_mib * 0.90))
        if sample.oom_14d and capped < sample.current_mib:
            proposed_mib = sample.current_mib
        else:
            proposed_mib = max(16, capped)

    if sample.current_mib > 0:
        rel_drift = abs(proposed_mib - sample.current_mib) / float(sample.current_mib)
    else:
        rel_drift = 1.0 if proposed_mib > 0 else 0.0

    # Pure > 15% relative threshold with no concrete MiB floor; skip no-op quantization rounds.
    drifted = sample.current_mib > 0 and proposed_mib != sample.current_mib and rel_drift > drift_threshold

    if raw_drifted and not drifted:
        if raw_target_mib < 16.0 and proposed_mib == 16:
            quantization_effect = "skipped_floor_16mi"
        elif limit_tight and proposed_mib < raw_target_mib:
            quantization_effect = "skipped_limit_step_down"
        elif proposed_mib == sample.current_mib:
            quantization_effect = "skipped_rounded_to_current"
        else:
            quantization_effect = "skipped_attenuated_below_threshold"
    elif not raw_drifted and drifted:
        quantization_effect = "promoted_above_threshold"
    else:
        quantization_effect = "none"

    return Recommendation(
        sample=sample,
        desired_raw_mib=desired_raw,
        proposed_mib=proposed_mib,
        rel_drift=rel_drift,
        drifted=drifted,
        oom_frozen=oom_frozen,
        limit_tight=limit_tight,
        vpa_used=vpa_used,
        has_telemetry=True,
        raw_target_mib=raw_target_mib,
        raw_rel_drift=raw_rel_drift,
        raw_drifted=raw_drifted,
        raw_direction=raw_direction,
        quantization_effect=quantization_effect,
        downsize_warmup=False,
        profile_tag=prof_tag,
    )


def summarize_quantization_impact(
    recs_by_key: dict[tuple[str, str, str, str], Recommendation],
    mapped_keys: set[tuple[str, str, str, str]],
) -> QuantizationImpact:
    """Aggregate how many >15% recommendations were skipped or promoted by quantization."""
    evaluated_count = 0
    no_telemetry_count = 0
    raw_drifted_count = 0
    quantized_drifted_count = 0
    downsize_warmup_count = 0
    skipped_by_kind = {k: 0 for k in SKIPPED_EFFECT_LABELS}
    skipped_by_direction = {"downsize": 0, "upsize": 0}
    skipped_by_bracket = {b: 0 for b in BRACKET_ORDER}
    skipped_mapped_count = 0
    skipped_unmapped_count = 0
    promoted_mapped_count = 0
    promoted_unmapped_count = 0
    skipped_list: list[tuple[bool, Recommendation]] = []
    promoted_list: list[tuple[bool, Recommendation]] = []

    for key, rec in recs_by_key.items():
        if not rec.has_telemetry:
            no_telemetry_count += 1
            continue
        evaluated_count += 1
        if rec.downsize_warmup:
            downsize_warmup_count += 1
        if rec.raw_drifted:
            raw_drifted_count += 1
        if rec.drifted:
            quantized_drifted_count += 1

        is_mapped = key in mapped_keys
        eff = rec.quantization_effect
        if eff in SKIPPED_EFFECT_LABELS:
            skipped_by_kind[eff] += 1
            if rec.raw_direction in skipped_by_direction:
                skipped_by_direction[rec.raw_direction] += 1
            skipped_by_bracket[size_bracket_for_mib(rec.raw_target_mib)] += 1
            if is_mapped:
                skipped_mapped_count += 1
            else:
                skipped_unmapped_count += 1
            skipped_list.append((is_mapped, rec))
        elif eff == "promoted_above_threshold":
            if is_mapped:
                promoted_mapped_count += 1
            else:
                promoted_unmapped_count += 1
            promoted_list.append((is_mapped, rec))

    sort_fn = lambda item: (
        -item[1].raw_rel_drift,
        item[1].sample.cluster,
        item[1].sample.namespace,
        item[1].sample.workload,
        item[1].sample.container,
    )
    skipped_list.sort(key=sort_fn)
    promoted_list.sort(key=sort_fn)

    return QuantizationImpact(
        evaluated_count=evaluated_count,
        no_telemetry_count=no_telemetry_count,
        raw_drifted_count=raw_drifted_count,
        quantized_drifted_count=quantized_drifted_count,
        skipped_by_kind=skipped_by_kind,
        skipped_by_direction=skipped_by_direction,
        skipped_by_bracket=skipped_by_bracket,
        skipped_mapped_count=skipped_mapped_count,
        skipped_unmapped_count=skipped_unmapped_count,
        promoted_count=promoted_mapped_count + promoted_unmapped_count,
        promoted_mapped_count=promoted_mapped_count,
        promoted_unmapped_count=promoted_unmapped_count,
        skipped_items=tuple(skipped_list),
        promoted_items=tuple(promoted_list),
        downsize_warmup_count=downsize_warmup_count,
    )


def format_quantization_log_line(impact: QuantizationImpact) -> str:
    """Render concise single-line summary of quantization impact for CronJob logs."""
    skipped_total = impact.skipped_mapped_count + impact.skipped_unmapped_count
    warmup_suffix = f" downsize_warmup={impact.downsize_warmup_count}" if impact.downsize_warmup_count > 0 else ""
    return (
        f"Quantization impact: evaluated={impact.evaluated_count} no_telemetry={impact.no_telemetry_count} "
        f"raw_drifted={impact.raw_drifted_count} quantized_drifted={impact.quantized_drifted_count} "
        f"skipped_total={skipped_total} (mapped={impact.skipped_mapped_count} unmapped={impact.skipped_unmapped_count}; "
        f"floor_16mi={impact.skipped_by_kind['skipped_floor_16mi']} "
        f"rounded_to_current={impact.skipped_by_kind['skipped_rounded_to_current']} "
        f"attenuated={impact.skipped_by_kind['skipped_attenuated_below_threshold']} "
        f"limit_step_down={impact.skipped_by_kind['skipped_limit_step_down']}; "
        f"downsize={impact.skipped_by_direction['downsize']} upsize={impact.skipped_by_direction['upsize']}) "
        f"promoted={impact.promoted_count} (mapped={impact.promoted_mapped_count} unmapped={impact.promoted_unmapped_count})"
        f"{warmup_suffix}"
    )


def strip_yaml_comment(text: str) -> str:
    """Remove trailing YAML comments outside single/double quotes."""
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if quote == '"' and ch == "\\":
            escaped = True
            continue
        if ch in ("'", '"'):
            if quote is None:
                quote = ch
            elif quote == ch:
                quote = None
            continue
        if ch == "#" and quote is None and (idx == 0 or text[idx - 1].isspace()):
            return text[:idx].rstrip()
    return text.rstrip()


def unquote_scalar(text: str) -> str:
    """Strip surrounding matching single or double quotes from a scalar."""
    s = strip_yaml_comment(text).strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _split_yaml_docs(lines: list[str]) -> list[tuple[int, int]]:
    """Return inclusive-exclusive line index ranges per YAML document."""
    seps = [idx for idx, line in enumerate(lines) if DOC_SEP_RE.match(line)]
    if not seps:
        return [(0, len(lines))]
    docs: list[tuple[int, int]] = []
    if seps[0] > 0 and any(line.strip() and not line.lstrip().startswith("#") for line in lines[: seps[0]]):
        docs.append((0, seps[0]))
    for idx, sep in enumerate(seps):
        end = seps[idx + 1] if idx + 1 < len(seps) else len(lines)
        docs.append((sep + 1, end))
    return docs


def _effective_line(lines: list[str], idx: int, dash_override: dict[int, int]) -> tuple[int, str] | None:
    """Return (indent, stripped_body) for non-blank/non-comment lines, normalizing '- key:' items."""
    raw = lines[idx].rstrip("\r\n")
    stripped = raw.lstrip(" ")
    if not stripped or stripped.startswith("#"):
        return None
    indent = len(raw) - len(stripped)
    if idx in dash_override:
        base_dash = dash_override[idx]
        if indent == base_dash and (stripped == "-" or stripped.startswith("- ")):
            after = stripped[2:].lstrip(" ") if len(stripped) > 1 else ""
            if not after or after.startswith("#"):
                return None
            return base_dash + (len(stripped) - len(after)), after
    return indent, stripped


def _parse_kv(body: str) -> tuple[str, str] | None:
    """Parse 'key: val' from an already-unindented line body."""
    m = re.match(r'^([A-Za-z0-9_.\"-]+)\s*:\s*(.*)$', body)
    if not m:
        return None
    return unquote_scalar(m.group(1)), m.group(2)


def _block_end(lines: list[str], start: int, end: int, min_indent: int, dash_override: dict[int, int]) -> int:
    """Find exclusive end index where content stops exceeding min_indent."""
    for i in range(start, end):
        eff = _effective_line(lines, i, dash_override)
        if eff is None:
            continue
        if eff[0] < min_indent:
            return i
    return end


def _doc_matches(lines: list[str], start: int, end: int, doc_match: dict[str, str]) -> bool:
    """Verify multi-doc YAML document kind and metadata.name match doc_match."""
    if not doc_match:
        return True
    try:
        if "kind" in doc_match:
            idx, val = _resolve_steps(lines, start, end, -1, ["kind"], {})
            if unquote_scalar(val) != doc_match["kind"]:
                return False
        if "name" in doc_match:
            idx, val = _resolve_steps(lines, start, end, -1, ["metadata", "name"], {})
            if unquote_scalar(val) != doc_match["name"]:
                return False
        return True
    except ValueError:
        return False


def _item_matches(lines: list[str], start: int, end: int, seq_indent: int, match_spec: dict[str, Any]) -> bool:
    """Check whether all key/value match conditions exist inside one YAML list item."""
    override = {start: seq_indent}
    for key, expected in match_spec.items():
        steps = key.split(".") if isinstance(key, str) else [str(key)]
        if isinstance(expected, dict):
            # Nested mapping match e.g. {"target": {"name": "kustomize-controller"}}
            for sub_k, sub_v in expected.items():
                try:
                    _idx, actual = _resolve_steps(lines, start, end, seq_indent, [*steps, str(sub_k)], override)
                except ValueError:
                    return False
                if unquote_scalar(actual) != str(sub_v):
                    return False
        else:
            try:
                _idx, actual = _resolve_steps(lines, start, end, seq_indent, steps, override)
            except ValueError:
                return False
            if unquote_scalar(actual) != str(expected):
                return False
    return True


def _resolve_steps(
    lines: list[str],
    start: int,
    end: int,
    parent_indent: int,
    steps: list[Any],
    dash_override: dict[int, int],
) -> tuple[int, str]:
    """Walk indentation-scoped YAML path steps and return (line_index, scalar_value)."""
    if not steps:
        raise ValueError("Empty YAML anchor steps")

    step = steps[0]
    if isinstance(step, dict):
        # Sequence element selector
        seq_indent: int | None = None
        for i in range(start, end):
            eff = _effective_line(lines, i, dash_override)
            if eff is None:
                continue
            ind, body = eff
            if ind <= parent_indent:
                break
            if ind > parent_indent:
                seq_indent = ind
                break
        if seq_indent is None:
            raise ValueError(f"Expected sequence item matching {step!r}")

        items: list[tuple[int, int]] = []
        i = start
        while i < end:
            raw = lines[i].rstrip("\r\n")
            st = raw.lstrip(" ")
            ind = len(raw) - len(st)
            if st and not st.startswith("#"):
                if ind < seq_indent:
                    break
                if ind == seq_indent and (st == "-" or st.startswith("- ")):
                    item_start = i
                    j = i + 1
                    while j < end:
                        r2 = lines[j].rstrip("\r\n")
                        s2 = r2.lstrip(" ")
                        ind2 = len(r2) - len(s2)
                        if s2 and not s2.startswith("#"):
                            if ind2 < seq_indent or (ind2 == seq_indent and (s2 == "-" or s2.startswith("- "))):
                                break
                        j += 1
                    items.append((item_start, j))
                    i = j
                    continue
            i += 1

        last_err: ValueError | None = None
        matched_any = False
        for item_start, item_end in items:
            if _item_matches(lines, item_start, item_end, seq_indent, step):
                matched_any = True
                if len(steps) == 1:
                    raise ValueError(f"Anchor cannot terminate on sequence matcher {step!r}")
                try:
                    return _resolve_steps(
                        lines,
                        item_start,
                        item_end,
                        seq_indent,
                        steps[1:],
                        {**dash_override, item_start: seq_indent},
                    )
                except ValueError as exc:
                    last_err = exc
        if matched_any and last_err is not None:
            raise last_err
        raise ValueError(f"No sequence item matched {step!r}")

    step_str = str(step)
    is_block_scalar = step_str.startswith("|")
    target_key = step_str[1:] if is_block_scalar else step_str

    map_indent: int | None = None
    i = start
    while i < end:
        eff = _effective_line(lines, i, dash_override)
        if eff is None:
            i += 1
            continue
        ind, body = eff
        if ind <= parent_indent:
            break
        if map_indent is None:
            map_indent = ind
        if ind != map_indent:
            i += 1
            continue
        kv = _parse_kv(body)
        if kv is None:
            i += 1
            continue
        key, inline_val = kv
        if key != target_key:
            i = _block_end(lines, i + 1, end, map_indent + 1, dash_override)
            continue

        if len(steps) == 1:
            if is_block_scalar:
                raise ValueError(f"Anchor cannot terminate on block scalar key {target_key!r}")
            scalar = strip_yaml_comment(inline_val).strip()
            if not scalar or scalar.startswith("|") or scalar.startswith(">"):
                raise ValueError(f"Key {target_key!r} at line {i + 1} has no inline scalar")
            return i, unquote_scalar(scalar)

        child_end = _block_end(lines, i + 1, end, map_indent + 1, dash_override)
        if is_block_scalar:
            if not strip_yaml_comment(inline_val).strip().startswith("|"):
                raise ValueError(f"Expected block scalar '|' at {target_key!r} line {i + 1}")
            inner_indent: int | None = None
            for k in range(i + 1, child_end):
                e2 = _effective_line(lines, k, {})
                if e2 is not None:
                    inner_indent = e2[0]
                    break
            if inner_indent is None:
                raise ValueError(f"Empty block scalar under {target_key!r}")
            return _resolve_steps(lines, i + 1, child_end, inner_indent - 1, steps[1:], {})

        return _resolve_steps(lines, i + 1, child_end, map_indent, steps[1:], dash_override)

    raise ValueError(f"YAML key {target_key!r} not found under parent indent {parent_indent}")


def resolve_yaml_anchor(content: str, anchor: dict[str, Any]) -> tuple[int, str]:
    """Locate anchored line index and scalar value in single- or multi-doc YAML text."""
    lines = content.splitlines(keepends=True)
    doc_match = anchor.get("doc_match") or {}
    path_steps = anchor["path"]
    for doc_start, doc_end in _split_yaml_docs(lines):
        if _doc_matches(lines, doc_start, doc_end, doc_match):
            return _resolve_steps(lines, doc_start, doc_end, -1, path_steps, {})
    raise ValueError(f"No YAML document matched {doc_match!r}")


def patch_yaml_anchor(content: str, anchor: dict[str, Any], new_scalar: str) -> tuple[str, int, str]:
    """Replace only the anchored YAML scalar line, preserving comments, quotes, and Go templates."""
    line_idx, old_scalar = resolve_yaml_anchor(content, anchor)
    lines = content.splitlines(keepends=True)
    target_line = lines[line_idx]

    newline = "\r\n" if target_line.endswith("\r\n") else ("\n" if target_line.endswith("\n") else "")
    body = target_line[: len(target_line) - len(newline)]
    last_key = str(anchor["path"][-1])

    # Match optional list prefix '- ' followed by '<key>: <quote><value><quote><trailing_comment>'
    pattern = re.compile(
        rf"^(\s*(?:-\s+)?)({re.escape(last_key)}\s*:\s*)(['\"]?)([^'\"#\r\n]*?)(\3)((?:\s*#.*)?)$"
    )
    m = pattern.match(body)
    if not m:
        raise ValueError(f"Could not safely rewrite YAML line {line_idx + 1}: {body!r}")

    prefix, key_colon, quote, _old_val, _q2, comment = m.groups()
    updated_line = f"{prefix}{key_colon}{quote}{new_scalar}{quote}{comment}{newline}"
    lines[line_idx] = updated_line
    new_content = "".join(lines)

    # Pre-commit invariant: re-resolve exact line and verify new value parses identically.
    verify_idx, verify_val = resolve_yaml_anchor(new_content, anchor)
    if verify_idx != line_idx or verify_val != new_scalar:
        raise RuntimeError(
            f"Post-patch anchor verification failed (got line {verify_idx} value {verify_val!r}, expected {line_idx} {new_scalar!r})"
        )
    return new_content, line_idx, old_scalar


class VMClient:
    """Prometheus/MetricsQL query client supporting local HTTP and Kamaji mTLS service proxy."""

    def __init__(self, endpoint: ClusterEndpoint, ssl_ctx: ssl.SSLContext | None = None) -> None:
        self.endpoint = endpoint
        self.ssl_ctx = ssl_ctx

    def query(self, promql: str) -> list[dict[str, Any]]:
        """Execute an instant PromQL query against VictoriaMetrics."""
        qs = urllib.parse.urlencode({"query": promql})
        url = f"{self.endpoint.base_url.rstrip('/')}/api/v1/query?{qs}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"VM query failed on {self.endpoint.name} ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"VM query failed on {self.endpoint.name}: {exc}") from exc

        if payload.get("status") != "success":
            raise RuntimeError(f"VM query error on {self.endpoint.name}: {payload}")
        return list((payload.get("data") or {}).get("result") or [])


def collect_cluster_metrics(
    client: VMClient,
    cluster: str,
    ignored_namespaces: set[str],
    namespace_profiles: dict[str, EvalProfile] | None = None,
) -> tuple[dict[str, int], dict[str, str], list[WorkloadSample]]:
    """Query VictoriaMetrics for one cluster and aggregate container & node metrics."""
    node_alloc: dict[str, int] = {}
    for row in client.query('kube_node_status_allocatable{resource="memory",unit="byte"}'):
        node = str((row.get("metric") or {}).get("node") or "")
        if node:
            node_alloc[node] = int(float(row["value"][1]))

    node_pool: dict[str, str] = {}
    for row in client.query('max by (node, role_homelab_pool) (container_memory_working_set_bytes{node!=""})'):
        m = row.get("metric") or {}
        node = str(m.get("node") or "")
        if node:
            node_pool[node] = str(m.get("role_homelab_pool") or "default")
    for node in node_alloc:
        node_pool.setdefault(node, "default")

    active_pods: set[tuple[str, str]] = set()
    for row in client.query('kube_pod_status_phase{phase=~"Running|Pending"} == 1'):
        m = row.get("metric") or {}
        ns, pod = str(m.get("namespace") or ""), str(m.get("pod") or "")
        if ns and pod:
            active_pods.add((ns, pod))

    pod_node: dict[tuple[str, str], str] = {}
    for row in client.query('kube_pod_info{node!=""}'):
        m = row.get("metric") or {}
        ns, pod, node = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("node") or "")
        if ns and pod and node:
            pod_node[(ns, pod)] = node

    pod_owner: dict[tuple[str, str], tuple[str, str]] = {}
    for row in client.query('kube_pod_owner{owner_kind!=""}'):
        m = row.get("metric") or {}
        ns, pod = str(m.get("namespace") or ""), str(m.get("pod") or "")
        kind, oname = str(m.get("owner_kind") or ""), str(m.get("owner_name") or "")
        if ns and pod and kind and oname:
            pod_owner[(ns, pod)] = (kind, oname)

    rs_owner: dict[tuple[str, str], str] = {}
    for row in client.query('kube_replicaset_owner{owner_kind="Deployment"}'):
        m = row.get("metric") or {}
        ns, rs, dep = str(m.get("namespace") or ""), str(m.get("replicaset") or ""), str(m.get("owner_name") or "")
        if ns and rs and dep:
            rs_owner[(ns, rs)] = dep

    pod_req: dict[tuple[str, str, str], int] = {}
    for row in client.query('kube_pod_container_resource_requests{resource="memory",unit="byte"}'):
        m = row.get("metric") or {}
        ns, pod, cont = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")
        if (ns, pod) in active_pods and cont:
            pod_req[(ns, pod, cont)] = int(float(row["value"][1]))

    pod_lim: dict[tuple[str, str, str], int] = {}
    for row in client.query('kube_pod_container_resource_limits{resource="memory",unit="byte"}'):
        m = row.get("metric") or {}
        ns, pod, cont = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")
        if (ns, pod) in active_pods and cont:
            pod_lim[(ns, pod, cont)] = int(float(row["value"][1]))

    # Include running Kubernetes native sidecar initContainers (restartPolicy: Always) without counting one-shot init steps.
    running_init_containers: set[tuple[str, str, str]] = set()
    for row in client.query("kube_pod_init_container_status_running == 1"):
        m = row.get("metric") or {}
        ns, pod, cont = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")
        if (ns, pod) in active_pods and cont:
            running_init_containers.add((ns, pod, cont))

    for row in client.query('kube_pod_init_container_resource_requests{resource="memory",unit="byte"}'):
        m = row.get("metric") or {}
        ns, pod, cont = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")
        if (ns, pod, cont) in running_init_containers:
            pod_req[(ns, pod, cont)] = int(float(row["value"][1]))

    for row in client.query('kube_pod_init_container_resource_limits{resource="memory",unit="byte"}'):
        m = row.get("metric") or {}
        ns, pod, cont = str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")
        if (ns, pod, cont) in running_init_containers:
            pod_lim[(ns, pod, cont)] = int(float(row["value"][1]))

    ws_p99: dict[tuple[str, str, str], float] = {}
    for row in client.query('quantile_over_time(0.99, container_memory_working_set_bytes{container!="",container!="POD"}[14d])'):
        m = row.get("metric") or {}
        key = (str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or ""))
        ws_p99[key] = float(row["value"][1])

    ws_max: dict[tuple[str, str, str], float] = {}
    for row in client.query('max_over_time(container_memory_working_set_bytes{container!="",container!="POD"}[14d])'):
        m = row.get("metric") or {}
        key = (str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or ""))
        ws_max[key] = float(row["value"][1])

    vpa_target: dict[tuple[str, str, str], float] = {}
    for row in client.query("max by (namespace, target_name, container) (kube_customresource_vpa_container_recommendation_target_memory_bytes)"):
        m = row.get("metric") or {}
        key = (str(m.get("namespace") or ""), str(m.get("target_name") or ""), str(m.get("container") or ""))
        vpa_target[key] = float(row["value"][1])

    vpa_upper: dict[tuple[str, str, str], float] = {}
    for row in client.query("max by (namespace, target_name, container) (kube_customresource_vpa_container_recommendation_upper_bound_memory_bytes)"):
        m = row.get("metric") or {}
        key = (str(m.get("namespace") or ""), str(m.get("target_name") or ""), str(m.get("container") or ""))
        vpa_upper[key] = float(row["value"][1])

    vpa_days: dict[tuple[str, str, str], int] = {}
    for row in client.query("max by (namespace, target_name, container) (count_over_time(kube_customresource_vpa_container_recommendation_target_memory_bytes[14d:1d]))"):
        m = row.get("metric") or {}
        key = (str(m.get("namespace") or ""), str(m.get("target_name") or ""), str(m.get("container") or ""))
        vpa_days[key] = int(float(row["value"][1]))

    oom_pods: set[tuple[str, str, str]] = set()
    for row in client.query('max_over_time(kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}[14d]) > 0'):
        m = row.get("metric") or {}
        oom_pods.add((str(m.get("namespace") or ""), str(m.get("pod") or ""), str(m.get("container") or "")))

    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for (ns, pod, cont), req_bytes in pod_req.items():
        if ns in ignored_namespaces:
            continue
        owner_kind, owner_name = pod_owner.get((ns, pod), ("", ""))
        if owner_kind in ("Node", "Job"):
            continue
        if owner_kind == "ReplicaSet":
            workload = rs_owner.get((ns, owner_name), owner_name)
        elif owner_kind in ("Deployment", "DaemonSet", "StatefulSet", "Cluster"):
            workload = owner_name
        else:
            workload = re.sub(r"-[0-9]+$", "", pod)

        gkey = (ns, workload, cont)
        bucket = grouped.setdefault(
            gkey,
            {
                "req_bytes": [],
                "lim_bytes": [],
                "p99_ws": 0.0,
                "max_ws": 0.0,
                "oom": False,
                "instances": [],
            },
        )
        bucket["req_bytes"].append(req_bytes)
        lim = pod_lim.get((ns, pod, cont), 0)
        if lim > 0:
            bucket["lim_bytes"].append(lim)
        bucket["p99_ws"] = max(bucket["p99_ws"], ws_p99.get((ns, pod, cont), 0.0))
        bucket["max_ws"] = max(bucket["max_ws"], ws_max.get((ns, pod, cont), 0.0))
        if (ns, pod, cont) in oom_pods:
            bucket["oom"] = True
        node = pod_node.get((ns, pod), "")
        if node:
            bucket["instances"].append((pod, node, req_bytes))

    active_namespaces = {ns for ns, _wl, _cont in grouped}
    custom_eval_bytes: dict[tuple[str, str, str], float] = {}
    custom_eval_days: dict[tuple[str, str, str], int] = {}
    for ns, prof in sorted((namespace_profiles or {}).items()):
        if ns not in active_namespaces:
            continue
        metric_expr = "container_memory_rss" if prof.metric == "rss" else "container_memory_working_set_bytes"
        agg_expr = (
            f'max by (namespace, wl, container) (label_replace({metric_expr}'
            f'{{namespace="{ns}",container!="",container!="POD"}}, "wl", "$1", "pod", '
            f'"^(.+?)(?:-[a-z0-9]{{6,10}}-[a-z0-9]{{5}}|-[0-9]+)$"))'
        )
        if prof.stat == "max":
            val_query = f"max_over_time(({agg_expr})[{prof.window}:5m])"
        else:
            val_query = f"quantile_over_time(0.99, ({agg_expr})[{prof.window}:5m])"
        days_query = f"count_over_time(({agg_expr})[{prof.window}:1d])"

        for row in client.query(val_query):
            m = row.get("metric") or {}
            wl, cont = str(m.get("wl") or ""), str(m.get("container") or "")
            if wl and cont:
                custom_eval_bytes[(ns, wl, cont)] = float(row["value"][1])

        for row in client.query(days_query):
            m = row.get("metric") or {}
            wl, cont = str(m.get("wl") or ""), str(m.get("container") or "")
            if wl and cont:
                custom_eval_days[(ns, wl, cont)] = int(float(row["value"][1]))

    samples: list[WorkloadSample] = []
    for (ns, workload, cont), b in sorted(grouped.items()):
        cur_mib = int(round(max(b["req_bytes"]) / MIB))
        lim_mib = int(round(min(b["lim_bytes"]) / MIB)) if b["lim_bytes"] else 0
        v_key = (ns, workload, cont)
        if ns in (namespace_profiles or {}):
            prof = (namespace_profiles or {})[ns]
            eval_bytes = custom_eval_bytes.get(v_key, 0.0)
            if eval_bytes <= 0.0 and prof.metric == "working_set":
                eval_bytes = b["max_ws"] if prof.stat == "max" else b["p99_ws"]
            obs_days = custom_eval_days.get(v_key, 0)
            max_bytes = max(b["max_ws"], eval_bytes)
        else:
            eval_bytes = b["p99_ws"]
            obs_days = 0
            max_bytes = b["max_ws"]
        samples.append(
            WorkloadSample(
                cluster=cluster,
                namespace=ns,
                workload=workload,
                container=cont,
                current_mib=cur_mib,
                p99_ws_mib=eval_bytes / MIB,
                max_ws_mib=max_bytes / MIB,
                vpa_target_mib=vpa_target.get(v_key, 0.0) / MIB,
                vpa_upper_mib=vpa_upper.get(v_key, 0.0) / MIB,
                vpa_days=vpa_days.get(v_key, 0),
                limit_mib=lim_mib,
                oom_14d=bool(b["oom"]),
                instances=tuple(b["instances"]),
                observed_days=obs_days,
            )
        )
    return node_alloc, node_pool, samples


class ForgejoHTTPError(RuntimeError):
    """Structured HTTP error raised by ForgejoClient with status code."""

    def __init__(self, status_code: int, message: str, detail: str = "") -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class ForgejoClient:
    """Stdlib Forgejo REST API v1 client."""

    def __init__(self, base_url: str, username: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        creds = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {creds}"

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        allow_404: bool = False,
    ) -> Any:
        """Execute an authenticated JSON HTTP request against Forgejo."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/json",
            "Authorization": self.auth_header,
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8").strip()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            if allow_404 and exc.code == 404:
                return None
            detail = exc.read().decode("utf-8", errors="replace")
            raise ForgejoHTTPError(exc.code, f"Forgejo {method} {path} failed ({exc.code}): {detail}", detail=detail) from exc

    def get_file(self, owner: str, repo: str, path: str, ref: str, *, allow_404: bool = False) -> tuple[str, str] | None:
        """Fetch decoded file text and git blob SHA at ref (or None if allow_404=True and missing)."""
        qref = urllib.parse.quote(ref, safe="")
        qpath = urllib.parse.quote(path.lstrip("/"), safe="/")
        obj = self.request("GET", f"/api/v1/repos/{owner}/{repo}/contents/{qpath}?ref={qref}", allow_404=allow_404)
        if obj is None and allow_404:
            return None
        if not isinstance(obj, dict) or "content" not in obj or "sha" not in obj:
            raise RuntimeError(f"Unexpected Forgejo contents response for {path}@{ref}")
        raw = base64.b64decode(obj["content"]).decode("utf-8")
        return raw, str(obj["sha"])

    def get_branch_head_sha(self, owner: str, repo: str, branch: str) -> str:
        """Return tip commit SHA for branch."""
        qbranch = urllib.parse.quote(branch, safe="")
        obj = self.request("GET", f"/api/v1/repos/{owner}/{repo}/branches/{qbranch}")
        return str(((obj or {}).get("commit") or {}).get("id") or "")

    def list_pr_files(self, owner: str, repo: str, pr_number: int) -> list[str]:
        """List all file paths modified in an open pull request."""
        files: list[str] = []
        page = 1
        while True:
            rows = self.request("GET", f"/api/v1/repos/{owner}/{repo}/pulls/{pr_number}/files?limit=100&page={page}") or []
            if not rows:
                break
            for item in rows:
                if isinstance(item, dict) and item.get("filename"):
                    files.append(str(item["filename"]))
            if len(rows) < 100:
                break
            page += 1
        return files

    def update_pr_rebase(self, owner: str, repo: str, pr_number: int) -> None:
        """Ask Forgejo to rebase pull request head onto base branch."""
        self.request("POST", f"/api/v1/repos/{owner}/{repo}/pulls/{pr_number}/update?style=rebase")

    def comment_issue(self, owner: str, repo: str, pr_number: int, body: str) -> None:
        """Post a comment on a pull request / issue."""
        self.request("POST", f"/api/v1/repos/{owner}/{repo}/issues/{pr_number}/comments", {"body": body})

    def close_pr(self, owner: str, repo: str, pr_number: int, *, body: str | None = None) -> None:
        """Close a pull request without merging and optionally update its body."""
        payload: dict[str, Any] = {"state": "closed"}
        if body is not None:
            payload["body"] = body
        self.request("PATCH", f"/api/v1/repos/{owner}/{repo}/pulls/{pr_number}", payload)

    def delete_branch(self, owner: str, repo: str, branch: str) -> None:
        """Delete a branch if it exists (idempotent on 404)."""
        qbranch = urllib.parse.quote(branch, safe="")
        self.request("DELETE", f"/api/v1/repos/{owner}/{repo}/branches/{qbranch}", allow_404=True)


def match_target_sample(
    target: dict[str, str],
    samples_by_key: dict[tuple[str, str, str, str], WorkloadSample],
) -> WorkloadSample | None:
    """Resolve one target descriptor against collected cluster samples (supports exact or prefix workload match)."""
    exact = (target["cluster"], target["namespace"], target["workload"], target["container"])
    if exact in samples_by_key:
        return samples_by_key[exact]

    # Prefix matching handles e.g. cluster-api / argocd / generated names when suffix differs cleanly.
    if target.get("match_prefix"):
        prefix = target["workload"]
        for (c, ns, wl, cont), smp in samples_by_key.items():
            if c == target["cluster"] and ns == target["namespace"] and cont == target["container"] and wl.startswith(prefix):
                return smp
    return None


def compute_capacity_summary(
    node_alloc: dict[tuple[str, str], int],
    node_pool: dict[tuple[str, str], str],
    samples: list[WorkloadSample],
    proposed_by_key: dict[tuple[str, str, str, str], int],
    *,
    warn_pct: float = 85.0,
    target_pct: float = 75.0,
) -> tuple[list[CapacityEntry], list[CapacityEntry]]:
    """Simulate current vs projected memory request % per node and per pool across all clusters."""
    node_cur_bytes: dict[tuple[str, str], int] = {k: 0 for k in node_alloc}
    node_proj_bytes: dict[tuple[str, str], int] = {k: 0 for k in node_alloc}

    for smp in samples:
        skey = (smp.cluster, smp.namespace, smp.workload, smp.container)
        override_mib = proposed_by_key.get(skey)
        for _pod, node, cur_bytes in smp.instances:
            nkey = (smp.cluster, node)
            if nkey not in node_alloc:
                continue
            node_cur_bytes[nkey] += cur_bytes
            node_proj_bytes[nkey] += (override_mib * MIB) if override_mib is not None else cur_bytes

    def build_entry(cluster: str, scope: str, name: str, alloc_b: int, cur_b: int, proj_b: int) -> CapacityEntry:
        alloc_mib = max(1, int(round(alloc_b / MIB)))
        cur_mib = cur_b / MIB
        proj_mib = proj_b / MIB
        cur_pct = (cur_b / alloc_b * 100.0) if alloc_b > 0 else 0.0
        proj_pct = (proj_b / alloc_b * 100.0) if alloc_b > 0 else 0.0
        free_mib = (alloc_b - proj_b) / MIB
        extra_mib = 0
        if proj_pct > warn_pct and alloc_b > 0:
            needed_total_b = proj_b / (target_pct / 100.0)
            extra_mib = max(0, int(math.ceil((needed_total_b - alloc_b) / MIB)))
        return CapacityEntry(
            cluster=cluster,
            scope=scope,
            name=name,
            allocatable_mib=alloc_mib,
            current_req_mib=cur_mib,
            projected_req_mib=proj_mib,
            current_pct=cur_pct,
            projected_pct=proj_pct,
            free_mib=free_mib,
            extra_ram_for_75_mib=extra_mib,
        )

    node_entries = [
        build_entry(cluster, "node", node, alloc_b, node_cur_bytes[(cluster, node)], node_proj_bytes[(cluster, node)])
        for (cluster, node), alloc_b in sorted(node_alloc.items())
    ]

    pool_buckets: dict[tuple[str, str], list[int]] = {}
    for (cluster, node), alloc_b in node_alloc.items():
        pool = node_pool.get((cluster, node), "default")
        agg = pool_buckets.setdefault((cluster, pool), [0, 0, 0])
        agg[0] += alloc_b
        agg[1] += node_cur_bytes[(cluster, node)]
        agg[2] += node_proj_bytes[(cluster, node)]

    pool_entries = [
        build_entry(cluster, "pool", pool, alloc_b, cur_b, proj_b)
        for (cluster, pool), (alloc_b, cur_b, proj_b) in sorted(pool_buckets.items())
    ]
    return node_entries, pool_entries


def build_state_and_fingerprint(edits: list[PlannedFileEdit], recs: list[Recommendation]) -> tuple[dict[str, Any], str]:
    """Build deterministic smart-close state JSON and sha256 fingerprint."""
    state: dict[str, Any] = {}
    for e in sorted(edits, key=lambda x: (x.path, x.entry_id)):
        key = f"{e.path}#{e.entry_id}"
        state[key] = {
            "proposed_mib": e.proposed_mib,
            "oom": e.oom_14d,
        }
    for r in sorted(recs, key=lambda x: (x.sample.cluster, x.sample.namespace, x.sample.workload, x.sample.container)):
        if r.sample.oom_14d and r.drifted:
            k = f"oom:{r.sample.cluster}/{r.sample.namespace}/{r.sample.workload}/{r.sample.container}"
            state[k] = {"proposed_mib": r.proposed_mib, "oom": True}
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    digest = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return state, digest


def should_reopen_after_close(
    cur_state: dict[str, Any],
    prev_body: str,
    *,
    drift_threshold: float = 0.15,
) -> tuple[bool, str]:
    """Suppress re-opening a closed PR unless a workload shifted >15%, entered drift, or OOMKilled."""
    m = STATE_RE.search(prev_body or "")
    if not m:
        return True, "no previous state metadata on closed PR"
    try:
        prev_state = json.loads(m.group(1))
    except json.JSONDecodeError:
        return True, "unparseable previous state metadata"

    for key, cur_val in cur_state.items():
        if key not in prev_state:
            return True, f"new drifted item {key}"
        prev_val = prev_state[key]
        if cur_val.get("oom") and not prev_val.get("oom"):
            return True, f"new OOMKill on {key}"
        prev_mib = float(prev_val.get("proposed_mib") or 0)
        cur_mib = float(cur_val.get("proposed_mib") or 0)
        if prev_mib <= 0 or abs(cur_mib - prev_mib) / prev_mib > drift_threshold:
            return True, f"{key} shifted >15% ({prev_mib:.0f} -> {cur_mib:.0f} MiB)"

    return False, "closed PR state still within <=15% drift with no new OOMKills"


def format_pr_body(
    *,
    run_date: str,
    edits: list[PlannedFileEdit],
    unmapped_drifted: list[Recommendation],
    node_entries: list[CapacityEntry],
    pool_entries: list[CapacityEntry],
    fingerprint: str,
    state: dict[str, Any],
    quantization_impact: QuantizationImpact | None = None,
    warn_pct: float = 85.0,
) -> tuple[str, list[CapacityEntry]]:
    """Render concise Markdown PR description with top >85% RAM warning banner when triggered."""
    over_budget = [e for e in (*pool_entries, *node_entries) if e.projected_pct > warn_pct]
    lines: list[str] = []

    if over_budget:
        lines.append("> [!WARNING]")
        lines.append(
            f"> **Node / Pool Memory Capacity Exceeds {warn_pct:.0f}% Requested After This PR**"
        )
        lines.append("> Requests are **not** artificially capped below `85%`. Review/pair with VM RAM expansion before merging:")
        lines.append(">")
        lines.append("> | Cluster | Scope | Name | Current % | Projected % | Projected Free | Add RAM for <=75% |")
        lines.append("> | --- | --- | --- | ---: | ---: | ---: | ---: |")
        for cap in over_budget:
            lines.append(
                f"> | `{cap.cluster}` | {cap.scope} | `{cap.name}` | {cap.current_pct:.1f}% | **{cap.projected_pct:.1f}%** | {cap.free_mib:.0f} MiB | **+{cap.extra_ram_for_75_mib} MiB** |"
            )
        lines.append("")

    unique_proposals: dict[str, PlannedFileEdit] = {}
    for edit in edits:
        unique_proposals.setdefault(edit.entry_id, edit)

    net_delta = sum(e.proposed_mib - e.current_file_mib for e in unique_proposals.values())
    lines.append(f"## Automated Memory Right-Sizing ({run_date})")
    lines.append("")
    lines.append(
        f"- **Trigger policy:** purely relative drift `> 15%` (`8/16/32/64 MiB` step quantization, min `16 MiB`, OOMKill downward freeze)"
    )
    lines.append(f"- **Proposed file edits:** `{len(edits)}` file(s) across `{len(unique_proposals)}` registry entries (representative net delta `{net_delta:+d} MiB`)")
    lines.append("")
    lines.append("### Proposed Request Changes")
    lines.append("")
    lines.append("| Clusters | Namespace / Workload | Container | File | Current | Proposed | Drift | Eval Usage | VPA Target | Flags |")
    lines.append("| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for e in sorted(edits, key=lambda x: (-x.rel_drift, x.path, x.entry_id)):
        flags: list[str] = []
        if e.profile_tag:
            flags.append(e.profile_tag)
        if e.oom_14d:
            flags.append("OOM-14d")
        if e.limit_tight:
            flags.append("limit-tight")
        flag_str = ", ".join(flags) if flags else "-"
        pct = ((e.proposed_mib - e.current_file_mib) / float(e.current_file_mib) * 100.0) if e.current_file_mib > 0 else 0.0
        vpa_str = f"{e.vpa_target_mib:.0f} MiB" if e.vpa_target_mib > 0 else "warmup"
        lines.append(
            f"| {e.summary_clusters} | `{e.namespace}/{e.workload}` | `{e.container}` | `{e.path}` | {e.current_file_mib}Mi | **{e.proposed_mib}Mi** | {pct:+.1f}% | {e.p99_ws_mib:.0f} MiB | {vpa_str} | {flag_str} |"
        )

    lines.append("")
    lines.append("### Cluster Pool Headroom After PR")
    lines.append("")
    lines.append("| Cluster | Pool | Allocatable | Current Req % | Projected Req % | Free After PR |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
    for p in pool_entries:
        mark = " **(! >85%)**" if p.projected_pct > warn_pct else ""
        lines.append(
            f"| `{p.cluster}` | `{p.name}` | {p.allocatable_mib} MiB | {p.current_pct:.1f}% | {p.projected_pct:.1f}%{mark} | {p.free_mib:.0f} MiB |"
        )

    if unmapped_drifted:
        lines.append("")
        lines.append("### Unmapped Drifted Workloads (>15% drift, read-only report)")
        lines.append("")
        lines.append("| Cluster | Namespace / Workload | Container | Current | Suggested | Drift | Eval Usage | Flags |")
        lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- |")
        for r in sorted(unmapped_drifted, key=lambda x: (-x.rel_drift, x.sample.cluster, x.sample.namespace, x.sample.workload)):
            s = r.sample
            flags = []
            if r.profile_tag:
                flags.append(r.profile_tag)
            if r.oom_frozen or s.oom_14d:
                flags.append("OOM-14d")
            if r.limit_tight:
                flags.append("limit-tight")
            pct = ((r.proposed_mib - s.current_mib) / float(s.current_mib) * 100.0) if s.current_mib > 0 else 0.0
            lines.append(
                f"| `{s.cluster}` | `{s.namespace}/{s.workload}` | `{s.container}` | {s.current_mib}Mi | {r.proposed_mib}Mi | {pct:+.1f}% | {s.p99_ws_mib:.0f} MiB | {', '.join(flags) or '-'} |"
            )

    if quantization_impact is not None:
        qi = quantization_impact
        skipped_total = qi.skipped_mapped_count + qi.skipped_unmapped_count
        no_tel_note = (
            f" ({qi.no_telemetry_count} without telemetry ignored)"
            if qi.no_telemetry_count > 0
            else ""
        )
        warmup_note = (
            f" ({qi.downsize_warmup_count} held in long-window downsize warmup)"
            if qi.downsize_warmup_count > 0
            else ""
        )
        kind_summary = ", ".join(
            f"{label}={qi.skipped_by_kind[key]}"
            for key, label in SKIPPED_EFFECT_LABELS.items()
        )
        bracket_summary = ", ".join(
            f"{b.split(' ', 1)[0]}={qi.skipped_by_bracket[b]}"
            for b in BRACKET_ORDER
        )
        lines.append("")
        lines.append("### Quantization Impact (vs Raw >15% Drift)")
        lines.append("")
        lines.append(f"- **Containers evaluated:** {qi.evaluated_count} with telemetry{no_tel_note}{warmup_note}")
        lines.append(
            f"- **Raw >15% vs Quantized >15%:** {qi.raw_drifted_count} raw candidates -> {qi.quantized_drifted_count} quantized candidates"
        )
        lines.append(
            f"- **Skipped by quantization:** {skipped_total} ({qi.skipped_mapped_count} mapped, {qi.skipped_unmapped_count} unmapped) — kinds: {kind_summary} | direction: downsize={qi.skipped_by_direction['downsize']}, upsize={qi.skipped_by_direction['upsize']} | brackets: {bracket_summary}"
        )
        lines.append(
            f"- **Promoted by quantization:** {qi.promoted_count} ({qi.promoted_mapped_count} mapped, {qi.promoted_unmapped_count} unmapped)"
        )
        affected_items = [*qi.skipped_items, *qi.promoted_items]
        if affected_items:
            lines.append("")
            lines.append("<details>")
            lines.append(
                f"<summary>Quantization-affected containers ({skipped_total} skipped, {qi.promoted_count} promoted)</summary>"
            )
            lines.append("")
            lines.append(
                "| Effect | Scope | Cluster | Namespace / Workload | Container | Current | Raw Target | Raw Drift | Quantized | Quantized Drift | Step Bracket |"
            )
            lines.append(
                "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |"
            )
            for is_mapped, r in affected_items:
                s = r.sample
                eff_label = SKIPPED_EFFECT_LABELS.get(r.quantization_effect, PROMOTED_EFFECT_LABEL)
                scope_label = "mapped" if is_mapped else "unmapped"
                raw_pct = ((r.raw_target_mib - s.current_mib) / float(s.current_mib) * 100.0) if s.current_mib > 0 else 0.0
                q_pct = ((r.proposed_mib - s.current_mib) / float(s.current_mib) * 100.0) if s.current_mib > 0 else 0.0
                bracket = size_bracket_for_mib(r.raw_target_mib)
                lines.append(
                    f"| {eff_label} | {scope_label} | `{s.cluster}` | `{s.namespace}/{s.workload}` | `{s.container}` | {s.current_mib}Mi | {r.raw_target_mib:.1f} MiB | {raw_pct:+.1f}% | {r.proposed_mib}Mi | {q_pct:+.1f}% | {bracket} |"
                )
            lines.append("")
            lines.append("</details>")

    lines.append("")
    lines.append(f"<!-- rightsizing-fingerprint: {fingerprint} -->")
    lines.append(f"<!-- rightsizing-state: {json.dumps(state, sort_keys=True, separators=(',', ':'))} -->")
    return "\n".join(lines) + "\n", over_budget


def send_ntfy(
    ntfy_url: str,
    token: str,
    *,
    title: str,
    body: str,
    click_url: str | None = None,
    has_capacity_warning: bool = False,
) -> None:
    """Send low-priority notification to ntfy-relay."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Title": title,
        "Priority": "low",
        "Tags": "warning,chart_with_upwards_trend" if has_capacity_warning else "chart_with_upwards_trend",
    }
    if click_url:
        headers["Click"] = click_url
    req = urllib.request.Request(ntfy_url, data=body.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"ntfy returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ntfy POST failed ({exc.code}): {detail}") from exc


def build_internal_ssl_context(tls_dir: Path) -> ssl.SSLContext:
    """Create mTLS SSLContext for kube-internal Kamaji service proxy."""
    ctx = ssl.create_default_context(cafile=str(tls_dir / "ca.crt"))
    ctx.load_cert_chain(certfile=str(tls_dir / "tls.crt"), keyfile=str(tls_dir / "tls.key"))
    return ctx


def sync_pull_request(
    *,
    forgejo: Any,
    owner: str,
    repo: str,
    base_branch: str,
    pr_branch: str,
    forgejo_email: str,
    run_date: str,
    planned_edits: list[PlannedFileEdit],
    main_cache: dict[str, tuple[str, str]],
    state: dict[str, Any],
    fingerprint: str,
    pr_body: str,
    over_budget: list[CapacityEntry],
    drift_threshold: float,
    unmapped_count: int,
    notify_fn: Any,
) -> str:
    """Create, update/rebase, close-and-recreate, or smart-close-skip the Forgejo right-sizing PR."""
    open_pulls = forgejo.request("GET", f"/api/v1/repos/{owner}/{repo}/pulls?state=open&limit=50") or []
    open_pr = next(
        (p for p in open_pulls if isinstance(p, dict) and ((p.get("head") or {}).get("ref") == pr_branch)),
        None,
    )

    if not planned_edits:
        if open_pr is not None:
            pr_num = int(open_pr["number"])
            old_body = str(open_pr.get("body") or "")
            new_body = old_body if SUPERSEDED_MARKER in old_body else (f"{old_body.rstrip()}\n{SUPERSEDED_MARKER}\n" if old_body else f"{SUPERSEDED_MARKER}\n")
            forgejo.comment_issue(owner, repo, pr_num, "All mapped workloads are now within <=15% drift; closing obsolete PR.")
            forgejo.close_pr(owner, repo, pr_num, body=new_body)
            forgejo.delete_branch(owner, repo, pr_branch)
            print(f"Closed obsolete PR #{pr_num} and deleted {pr_branch} (all mapped workloads within <=15% drift).", flush=True)
            return "closed_obsolete"
        print(
            f"No mapped files exceed {drift_threshold * 100:.0f}% drift (unmapped_drifted={unmapped_count}); exiting silently.",
            flush=True,
        )
        return "noop"

    recreated = False
    rebased = False
    if open_pr is not None:
        pr_num = int(open_pr["number"])
        prev_body = str(open_pr.get("body") or "")
        prev_fp_m = META_RE.search(prev_body)
        same_fp = bool(prev_fp_m and prev_fp_m.group(1) == fingerprint)

        main_head_sha = forgejo.get_branch_head_sha(owner, repo, base_branch)
        pr_base_sha = str((open_pr.get("base") or {}).get("sha") or "")
        needs_rebase = bool(main_head_sha and pr_base_sha != main_head_sha) or (open_pr.get("mergeable") is False)

        if same_fp and not needs_rebase:
            print(f"Open PR #{pr_num} already up-to-date with {base_branch} and matches {fingerprint}; skipping.", flush=True)
            return "unchanged"

        if needs_rebase:
            try:
                forgejo.update_pr_rebase(owner, repo, pr_num)
                rebased = True
                print(f"Rebased open PR #{pr_num} onto {base_branch} ({main_head_sha[:12]}).", flush=True)
            except ForgejoHTTPError as exc:
                print(
                    f"Rebase of open PR #{pr_num} onto {base_branch} failed ({exc.status_code}); closing and recreating a fresh PR.",
                    flush=True,
                )
                superseded_body = (
                    prev_body
                    if SUPERSEDED_MARKER in prev_body
                    else (f"{prev_body.rstrip()}\n{SUPERSEDED_MARKER}\n" if prev_body else f"{SUPERSEDED_MARKER}\n")
                )
                forgejo.comment_issue(
                    owner,
                    repo,
                    pr_num,
                    f"Automated rebase onto `{base_branch}` failed (HTTP {exc.status_code}); closing and recreating a fresh PR from `{base_branch}`.",
                )
                forgejo.close_pr(owner, repo, pr_num, body=superseded_body)
                forgejo.delete_branch(owner, repo, pr_branch)
                open_pr = None
                recreated = True

    if open_pr is None and not recreated:
        closed_pulls = forgejo.request(
            "GET", f"/api/v1/repos/{owner}/{repo}/pulls?state=closed&sort=recentupdate&limit=20"
        ) or []
        last_closed = next(
            (
                p
                for p in closed_pulls
                if isinstance(p, dict)
                and not p.get("merged")
                and ((p.get("head") or {}).get("ref") == pr_branch)
                and SUPERSEDED_MARKER not in str(p.get("body") or "")
            ),
            None,
        )
        if last_closed is not None:
            reopen, reason = should_reopen_after_close(state, str(last_closed.get("body") or ""), drift_threshold=drift_threshold)
            if not reopen:
                print(f"Smart-close suppression after closed PR #{last_closed['number']}: {reason}", flush=True)
                return "smart_close_suppressed"
            print(f"Re-opening after closed PR #{last_closed['number']}: {reason}", flush=True)

    # Always patch from clean base branch contents.
    staged_content: dict[str, str] = {}
    for edit in planned_edits:
        if edit.path not in staged_content:
            staged_content[edit.path] = main_cache[edit.path][0]
        new_text, _line_idx, _old_scalar = patch_yaml_anchor(
            staged_content[edit.path], edit.anchor, format_mib(edit.proposed_mib)
        )
        staged_content[edit.path] = new_text

    if open_pr is None:
        forgejo.delete_branch(owner, repo, pr_branch)

    commit_files: list[dict[str, str]] = []
    if open_pr is not None:
        pr_num = int(open_pr["number"])
        prev_pr_files = forgejo.list_pr_files(owner, repo, pr_num)
        desired_files = dict(staged_content)
        # Revert any stale file touched by an earlier run of this PR that is no longer drifted.
        for stale_path in prev_pr_files:
            if stale_path in desired_files:
                continue
            main_entry = main_cache.get(stale_path) or forgejo.get_file(owner, repo, stale_path, base_branch, allow_404=True)
            if main_entry is not None:
                desired_files[stale_path] = main_entry[0]
            else:
                branch_entry = forgejo.get_file(owner, repo, stale_path, pr_branch, allow_404=True)
                if branch_entry is not None:
                    commit_files.append({"operation": "delete", "path": stale_path, "sha": branch_entry[1]})

        for path, new_text in sorted(desired_files.items()):
            branch_entry = forgejo.get_file(owner, repo, path, pr_branch, allow_404=True)
            if branch_entry is None:
                commit_files.append(
                    {
                        "operation": "create",
                        "path": path,
                        "content": base64.b64encode(new_text.encode("utf-8")).decode("ascii"),
                    }
                )
            else:
                cur_txt, target_sha = branch_entry
                if cur_txt != new_text:
                    commit_files.append(
                        {
                            "operation": "update",
                            "path": path,
                            "content": base64.b64encode(new_text.encode("utf-8")).decode("ascii"),
                            "sha": target_sha,
                        }
                    )
    else:
        for path, new_text in sorted(staged_content.items()):
            commit_files.append(
                {
                    "operation": "update",
                    "path": path,
                    "content": base64.b64encode(new_text.encode("utf-8")).decode("ascii"),
                    "sha": main_cache[path][1],
                }
            )

    if commit_files:
        commit_payload: dict[str, Any] = {
            "files": commit_files,
            "message": f"Align container memory requests ({run_date}).",
            "branch": pr_branch if open_pr is not None else base_branch,
            "author": {"name": "Rightsizing Bot", "email": forgejo_email},
            "committer": {"name": "Rightsizing Bot", "email": forgejo_email},
        }
        if open_pr is None:
            commit_payload["new_branch"] = pr_branch
        forgejo.request("POST", f"/api/v1/repos/{owner}/{repo}/contents", commit_payload)

    pr_title = f"[rightsizing] Weekly memory request alignment ({run_date})"
    if open_pr is not None:
        pr_obj = forgejo.request(
            "PATCH",
            f"/api/v1/repos/{owner}/{repo}/pulls/{open_pr['number']}",
            {"title": pr_title, "body": pr_body},
        )
        action = "Rebased and updated" if rebased else "Updated"
    else:
        pr_obj = forgejo.request(
            "POST",
            f"/api/v1/repos/{owner}/{repo}/pulls",
            {"title": pr_title, "body": pr_body, "head": pr_branch, "base": base_branch},
        )
        action = "Recreated" if recreated else "Opened"

    pr_url = str((pr_obj or {}).get("html_url") or "")
    warn_tag = " [RAM >85% warning]" if over_budget else ""
    ntfy_title = f"{action} weekly memory right-sizing PR{warn_tag}"
    ntfy_msg = f"Updated {len(staged_content)} file(s) from VPA/telemetry."
    if over_budget:
        over_names = ", ".join(f"{c.cluster}/{c.name} ({c.projected_pct:.0f}%)" for c in over_budget[:4])
        ntfy_msg += f" Exceeds 85%: {over_names}."
    if pr_url:
        ntfy_msg += f" {pr_url}"

    notify_fn(ntfy_title, ntfy_msg, pr_url or None, bool(over_budget))
    print(f"{action} PR {pr_url} and notified ntfy ({len(commit_files)} file ops).", flush=True)
    return action.lower().replace(" ", "_")


def main() -> int:
    """Execute weekly memory right-sizing evaluation and optional Forgejo PR sync."""
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() in ("1", "true", "yes")
    drift_threshold = float(require_env("DRIFT_THRESHOLD", "0.15"))
    vpa_min_days = int(require_env("VPA_MIN_DAYS", "7"))
    warn_pct = float(require_env("RAM_WARNING_PCT", "85.0"))
    target_pct = float(require_env("RAM_TARGET_PCT", "75.0"))
    raw_ignored = os.environ.get("IGNORED_NAMESPACES", "")
    ignored_ns = {s.strip() for s in raw_ignored.split(",") if s.strip()}

    owner = require_env("FORGEJO_OWNER", "homelab")
    repo = require_env("FORGEJO_REPO", "homelab")
    base_branch = require_env("FORGEJO_BASE_BRANCH", "main")
    pr_branch = require_env("FORGEJO_PR_BRANCH", "rightsizing/weekly")
    api_base = require_env("FORGEJO_API_BASE", "http://forgejo-http.forgejo.svc.cluster.local:3000")
    forgejo_user = read_secret_file(require_env("FORGEJO_USERNAME_PATH", "/run/secrets/forgejo/username"))
    forgejo_pass = read_secret_file(require_env("FORGEJO_PASSWORD_PATH", "/run/secrets/forgejo/password"))
    forgejo_email = require_env("FORGEJO_GIT_EMAIL", "rightsizing-bot@platform.kube.internal.jackie.gg")

    ntfy_url = require_env("NTFY_URL", "http://ntfy-relay.monitoring.svc.cluster.local:8080/homelab-info")
    ntfy_token = read_secret_file(require_env("NTFY_TOKEN_PATH", "/run/secrets/ntfy/token"))

    workloads_cfg = json.loads(Path(require_env("WORKLOADS_PATH", "/opt/config/workloads.json")).read_text(encoding="utf-8"))
    namespace_profiles = parse_namespace_profiles(workloads_cfg.get("namespace_profiles"))
    registry_entries = workloads_cfg["workloads"]

    platform_vm = require_env("PLATFORM_VM_URL", "http://vmauth-vm-query.monitoring.svc.cluster.local:8427")
    internal_api = require_env("INTERNAL_API_BASE", "https://kube-internal.tenant-internal.svc.cluster.local:6443").rstrip("/")
    internal_tls = build_internal_ssl_context(Path(require_env("INTERNAL_TLS_DIR", "/run/secrets/kube-internal-tls")))

    endpoints = (
        ClusterEndpoint("kube-platform", platform_vm, mtls=False),
        ClusterEndpoint("kube-internal", f"{internal_api}/api/v1/namespaces/monitoring/services/http:vmauth-vm-query:8427/proxy", mtls=True),
        ClusterEndpoint("kube-dmz", f"{internal_api}/api/v1/namespaces/monitoring/services/http:vmauth-dmz-query:8427/proxy", mtls=True),
        ClusterEndpoint("kube-oci", f"{internal_api}/api/v1/namespaces/monitoring/services/http:vmauth-oci-query:8427/proxy", mtls=True),
    )

    all_node_alloc: dict[tuple[str, str], int] = {}
    all_node_pool: dict[tuple[str, str], str] = {}
    all_samples: list[WorkloadSample] = []

    for ep in endpoints:
        vm = VMClient(ep, ssl_ctx=internal_tls if ep.mtls else None)
        n_alloc, n_pool, samples = collect_cluster_metrics(vm, ep.name, ignored_ns, namespace_profiles)
        for node, val in n_alloc.items():
            all_node_alloc[(ep.name, node)] = val
        for node, pool in n_pool.items():
            all_node_pool[(ep.name, node)] = pool
        all_samples.extend(samples)
        print(f"Collected {len(samples)} workload containers across {len(n_alloc)} nodes on {ep.name}", flush=True)

    samples_by_key = {(s.cluster, s.namespace, s.workload, s.container): s for s in all_samples}
    recs_by_key = {
        k: compute_recommendation(
            s,
            drift_threshold=drift_threshold,
            vpa_min_days=vpa_min_days,
            profile=namespace_profiles.get(s.namespace, DEFAULT_PROFILE),
        )
        for k, s in samples_by_key.items()
    }

    mapped_keys: set[tuple[str, str, str, str]] = set()
    forgejo = ForgejoClient(api_base, forgejo_user, forgejo_pass)

    main_cache: dict[str, tuple[str, str]] = {}
    planned_edits: list[PlannedFileEdit] = []
    proposed_override_for_capacity: dict[tuple[str, str, str, str], int] = {}

    for entry in registry_entries:
        matched_recs: list[Recommendation] = []
        for target in entry["targets"]:
            smp = match_target_sample(target, samples_by_key)
            if smp is None:
                continue
            skey = (smp.cluster, smp.namespace, smp.workload, smp.container)
            mapped_keys.add(skey)
            matched_recs.append(recs_by_key[skey])

        if not matched_recs:
            continue

        agg_proposed = max(r.proposed_mib for r in matched_recs)
        any_oom = any(r.sample.oom_14d for r in matched_recs)
        any_tight = any(r.limit_tight for r in matched_recs)
        max_p99 = max(r.sample.p99_ws_mib for r in matched_recs)
        max_vpa = max(r.sample.vpa_target_mib for r in matched_recs)
        profile_tag = ", ".join(sorted({r.profile_tag for r in matched_recs if r.profile_tag}))
        if any_oom:
            max_cur = max(r.sample.current_mib for r in matched_recs)
            if agg_proposed < max_cur:
                agg_proposed = max_cur

        anchor = entry["anchor"]
        cluster_label = ", ".join(sorted({r.sample.cluster for r in matched_recs}))
        rep = matched_recs[0].sample

        entry_changed_any_file = False
        for rel_path in entry["paths"]:
            if rel_path not in main_cache:
                cached = forgejo.get_file(owner, repo, rel_path, base_branch)
                assert cached is not None
                main_cache[rel_path] = cached
            content, _sha = main_cache[rel_path]
            _line_idx, raw_scalar = resolve_yaml_anchor(content, anchor)
            file_cur_mib = int(round(parse_k8s_memory_bytes(raw_scalar) / MIB))
            file_drift = abs(agg_proposed - file_cur_mib) / float(file_cur_mib) if file_cur_mib > 0 else 1.0
            if file_cur_mib > 0 and agg_proposed != file_cur_mib and file_drift > drift_threshold:
                entry_changed_any_file = True
                planned_edits.append(
                    PlannedFileEdit(
                        entry_id=entry["id"],
                        path=rel_path,
                        anchor=anchor,
                        current_file_mib=file_cur_mib,
                        proposed_mib=agg_proposed,
                        rel_drift=file_drift,
                        summary_clusters=cluster_label,
                        namespace=rep.namespace,
                        workload=rep.workload,
                        container=rep.container,
                        p99_ws_mib=max_p99,
                        vpa_target_mib=max_vpa,
                        oom_14d=any_oom,
                        limit_tight=any_tight,
                        profile_tag=profile_tag,
                    )
                )

        if entry_changed_any_file:
            for r in matched_recs:
                proposed_override_for_capacity[
                    (r.sample.cluster, r.sample.namespace, r.sample.workload, r.sample.container)
                ] = agg_proposed

    unmapped_drifted = [
        r for k, r in recs_by_key.items() if k not in mapped_keys and r.drifted
    ]
    quantization_impact = summarize_quantization_impact(recs_by_key, mapped_keys)
    print(format_quantization_log_line(quantization_impact), flush=True)

    node_entries, pool_entries = compute_capacity_summary(
        all_node_alloc,
        all_node_pool,
        all_samples,
        proposed_override_for_capacity,
        warn_pct=warn_pct,
        target_pct=target_pct,
    )

    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    state, fingerprint = build_state_and_fingerprint(planned_edits, unmapped_drifted)
    pr_body, over_budget = format_pr_body(
        run_date=run_date,
        edits=planned_edits,
        unmapped_drifted=unmapped_drifted,
        node_entries=node_entries,
        pool_entries=pool_entries,
        fingerprint=fingerprint,
        state=state,
        quantization_impact=quantization_impact,
        warn_pct=warn_pct,
    )

    if dry_run:
        print(
            f"DRY_RUN complete: mapped_edits={len(planned_edits)} unmapped_drifted={len(unmapped_drifted)} over_85_alerts={len(over_budget)}",
            flush=True,
        )
        print(pr_body, flush=True)
        return 0

    sync_pull_request(
        forgejo=forgejo,
        owner=owner,
        repo=repo,
        base_branch=base_branch,
        pr_branch=pr_branch,
        forgejo_email=forgejo_email,
        run_date=run_date,
        planned_edits=planned_edits,
        main_cache=main_cache,
        state=state,
        fingerprint=fingerprint,
        pr_body=pr_body,
        over_budget=over_budget,
        drift_threshold=drift_threshold,
        unmapped_count=len(unmapped_drifted),
        notify_fn=lambda title, msg, click_url, has_warn: send_ntfy(
            ntfy_url,
            ntfy_token,
            title=title,
            body=msg,
            click_url=click_url,
            has_capacity_warning=has_warn,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
