#!/usr/bin/env python3
"""Dynamic static and Helm validation for Kubernetes manifests."""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
from dataclasses import dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
from typing import Any, Callable, Iterable
import urllib.error
import urllib.parse
import urllib.request

try:
    import yaml
except ModuleNotFoundError as exc:
    venv_python = Path.home() / ".venv" / "ansible" / "bin" / "python3"
    raise SystemExit(f"PyYAML is required ({exc}). Run with: {venv_python} {__file__}") from exc

KUBERNETES_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = KUBERNETES_ROOT.parent
SCAN_ROOTS = ("components", "tenants", "clusters")
FLUX_KS_PREFIX = "kustomize.toolkit.fluxcd.io/"
FLUX_AG_PREFIX = "source.extensions.fluxcd.io/"
VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)(?::-(.*?))?\}")
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_-]+)\}")
WORKLOAD_KINDS = frozenset({"Deployment", "DaemonSet", "StatefulSet"})
# Reserve ~174 KiB headroom below Kubernetes's 1,048,576-byte Secret cap for release metadata/fields.
MAX_HELM_SECRET_BYTES = 850 * 1024
DEFAULT_RIGHTSIZING_IMAGE = "harbor.platform.kube.internal.jackie.gg/artifacts/rightsizing-bot:v0.5.0"


@dataclass(frozen=True)
class RepoSpec:
    """HelmRepository source details."""

    repo_type: str
    url: str


@dataclass(frozen=True)
class ConfigMapEntry:
    """Rendered ConfigMap with its Flux postBuild substitution context."""

    data: dict[str, str]
    subs: dict[str, str]
    substitute_enabled: bool


@dataclass(frozen=True)
class HelmReleaseSpec:
    """Resolved Flux HelmRelease parameters needed for helm template."""

    cluster: str
    kustomization: str
    name: str
    namespace: str
    release_name: str
    target_namespace: str
    source_kind: str
    chart: str
    version: str | None
    repo: RepoSpec | None
    values_yamls: tuple[str, ...]

    @property
    def label(self) -> str:
        """Human-readable identifier for lint error output."""
        return f"{self.cluster}/{self.kustomization}/{self.name}"


@dataclass
class ClusterFluxState:
    """Collected Flux DAG, ArtifactGenerators, Kustomizations, and HelmReleases for one cluster."""

    name: str
    dag_nodes: dict[tuple[str, str], list[tuple[str, str]]]
    kustomizations: list[tuple[Path, dict]]
    artifact_dirs: dict[tuple[str, str], list[Path]]
    ag_count: int
    releases: list[HelmReleaseSpec]
    errors: list[str]


def run_cmd(args: list[str], cwd: Path = KUBERNETES_ROOT) -> str:
    """Run a subprocess and raise RuntimeError with stderr/stdout context on failure."""
    proc = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        tail = "\n".join(detail.splitlines()[-20:]) if detail else f"exit code {proc.returncode}"
        raise RuntimeError(f"Command {' '.join(args)} failed:\n{tail}")
    return proc.stdout


def kustomize_build(directory: Path, cache: dict[Path, str]) -> str:
    """Render a Kustomize directory once and cache stdout."""
    resolved = directory.resolve()
    if resolved not in cache:
        cache[resolved] = run_cmd(["kubectl", "kustomize", "--enable-helm", str(resolved)])
    return cache[resolved]


def substitute_vars(text: str, subs: dict[str, str], enabled: bool) -> str:
    """Apply Flux postBuild ${var} and ${var:-default} substitutions."""
    if not enabled or not subs:
        return text
    return VAR_PATTERN.sub(
        lambda m: subs[m.group(1)] if m.group(1) in subs else (m.group(2) if m.group(2) is not None else m.group(0)),
        text,
    )


def run_parallel[T](items: Iterable[T], fn: Callable[[T], None], label_fn: Callable[[T], str], max_workers: int) -> list[str]:
    """Execute checks concurrently and return sorted failure messages."""
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fn, item): label_fn(item) for item in items}
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:
                errors.append(f"{futures[fut]}: {exc}")
    return sorted(errors)


def find_files(root: Path, subdirs: tuple[str, ...], patterns: tuple[str, ...], exclude_part: str | None = None) -> list[Path]:
    """Collect matching files under given subdirectories, optionally excluding a path segment."""
    found: set[Path] = set()
    for sub in subdirs:
        base = root / sub
        if not base.exists():
            continue
        for pat in patterns:
            for path in base.rglob(pat):
                if not exclude_part or exclude_part not in path.parts:
                    found.add(path)
    return sorted(found)


def find_kustomization_dirs(root: Path) -> list[Path]:
    """Return directories containing standalone Kustomization manifests (skipping Components)."""
    dirs: list[Path] = []
    for path in find_files(root, SCAN_ROOTS, ("kustomization.yaml",)):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(doc, dict) and doc.get("kind") == "Component":
                continue
        except Exception:
            pass  # Invalid kustomization.yaml will surface in kubectl kustomize below.
        dirs.append(path.parent)
    return dirs


def resolve_ks_dir(spec_path: str) -> Path:
    """Resolve a Flux Kustomization spec.path relative to kubernetes/ or repo root."""
    rel = spec_path.strip().lstrip("./")
    return ((REPO_ROOT / rel) if rel.startswith("kubernetes/") else (KUBERNETES_ROOT / rel)).resolve()


def _record_helm_repository(doc: dict, repos: dict[tuple[str, str], RepoSpec]) -> None:
    """Register a HelmRepository manifest in the lookup map."""
    meta = doc.get("metadata", {})
    ns = str(meta.get("namespace") or "flux-system")
    spec = doc.get("spec", {})
    repos[(ns, str(meta["name"]))] = RepoSpec(str(spec.get("type") or "http"), str(spec["url"]))


def _parse_alias_ref(ref: str, valid_aliases: set[str], label: str) -> tuple[str, str]:
    """Parse an '@<alias>/<subpath>' reference used by ArtifactGenerator."""
    m = re.match(r"^@([a-z0-9](?:[a-z0-9_-]*[a-z0-9])?)/(.*)$", ref)
    if not m or m.group(1) not in valid_aliases:
        raise ValueError(f"{label}: invalid or unknown source reference {ref!r}")
    return m.group(1), m.group(2)


def _sub_caps(text: str, caps: dict[str, str], label: str) -> str:
    """Substitute '{capture}' placeholders and reject unresolved captures."""
    out = PLACEHOLDER_RE.sub(lambda m: caps.get(m.group(1), m.group(0)), text)
    if unresolved := PLACEHOLDER_RE.findall(out):
        raise ValueError(f"{label}: unresolved placeholder(s): {', '.join(unresolved)}")
    return out


def _expand_path_pattern(path_pattern: str, aliases: set[str], label: str) -> list[dict[str, str]]:
    """Expand '@<alias>/<dir-pattern>' captures against matching directories under REPO_ROOT."""
    _, raw_pat = _parse_alias_ref(path_pattern.strip(), aliases, label)
    segs = [s for s in raw_pat.strip("/").split("/") if s]
    if not segs:
        raise ValueError(f"{label}: empty pathPattern {path_pattern!r}")
    glob_pat = "/".join("*" if PLACEHOLDER_RE.fullmatch(s) else s for s in segs)
    matches = []
    for d in sorted(REPO_ROOT.glob(glob_pat)):
        if not d.is_dir():
            continue
        parts = d.resolve().relative_to(REPO_ROOT).parts
        if len(parts) == len(segs) and not any(p.startswith(".") for p in parts):
            matches.append({m.group(1): act for pat, act in zip(segs, parts) if (m := PLACEHOLDER_RE.fullmatch(pat))})
    if not matches:
        raise ValueError(f"{label}: pathPattern {path_pattern!r} matched 0 directories")
    return sorted(matches, key=lambda d: sorted(d.items()))


def _expand_artifact_generators(
    cluster: str, ag_docs: list[dict], errors: list[str]
) -> tuple[dict[tuple[str, str], list[Path]], dict[tuple[str, str], Path]]:
    """Expand ArtifactGenerators into source directory allowlists and local chart directories."""
    artifact_dirs: dict[tuple[str, str], list[Path]] = {}
    chart_dirs: dict[tuple[str, str], Path] = {}
    for doc in ag_docs:
        meta, spec = doc.get("metadata") or {}, doc.get("spec") or {}
        ag_ns = str(meta.get("namespace") or "flux-system")
        ag_label = f"ArtifactGenerator {cluster} {ag_ns}/{meta['name']}"
        sources = spec.get("sources") or []
        aliases = {str(s.get("alias") or "") for s in sources if s.get("kind") == "GitRepository"}
        if len(aliases) != len(sources):
            errors.append(f"{ag_label}: duplicate or non-GitRepository source alias")
            continue
        pp = spec.get("pathPattern")
        try:
            capture_sets = _expand_path_pattern(str(pp), aliases, ag_label) if pp else [{}]
        except ValueError as exc:
            errors.append(str(exc))
            continue

        for caps in capture_sets:
            for tmpl in spec.get("artifacts") or []:
                if tmpl.get("revision") is not None or tmpl.get("originRevision") is not None:
                    errors.append(f"{ag_label}: omit revision/originRevision so digests remain content-addressed")
                    continue
                try:
                    sub = (lambda v: _sub_caps(str(v), caps, ag_label)) if pp else str
                    key = (sub(tmpl.get("namespace") or ag_ns), sub(tmpl["name"]))
                    if key in artifact_dirs:
                        raise ValueError(f"{ag_label}: duplicate ExternalArtifact {key[0]}/{key[1]}")
                    included: list[Path] = []
                    for op in tmpl.get("copy") or []:
                        raw_from, raw_to = sub(op["from"]), sub(op["to"])
                        _, rel_from = _parse_alias_ref(raw_from, aliases, f"{ag_label} ({key[0]}/{key[1]})")
                        if not raw_to.startswith("@artifact/") or any(p in (".", "..") for p in raw_to.split("/")):
                            raise ValueError(f"{ag_label} ({key[0]}/{key[1]}): invalid copy[].to {raw_to!r}")
                        if not rel_from.endswith("/**"):
                            raise ValueError(f"{ag_label} ({key[0]}/{key[1]}): expected '/**', got {raw_from!r}")
                        dir_rel = rel_from.removesuffix("/**").strip("/")
                        src_dir = (REPO_ROOT / dir_rel).resolve()
                        if not src_dir.is_dir() or not any(p.is_file() for p in src_dir.rglob("*")):
                            if not op.get("optional"):
                                raise ValueError(f"{ag_label} ({key[0]}/{key[1]}): required {raw_from!r} empty")
                            continue
                        included.append(src_dir)
                        if (src_dir / "Chart.yaml").is_file():
                            chart_dirs[key] = src_dir
                        elif raw_to.removeprefix("@artifact/").strip("/") != dir_rel:
                            raise ValueError(f"{ag_label} ({key[0]}/{key[1]}): {raw_to!r} must preserve {dir_rel!r}")
                    if not included:
                        raise ValueError(f"{ag_label} ({key[0]}/{key[1]}): produced empty artifact")
                    artifact_dirs[key] = included
                except ValueError as exc:
                    errors.append(str(exc))
    return artifact_dirs, chart_dirs


def _resolve_helm_release(
    cluster: str,
    ks_name: str,
    hr_doc: dict,
    cms: dict[tuple[str, str], ConfigMapEntry],
    repos: dict[tuple[str, str], RepoSpec],
    chart_artifacts: dict[tuple[str, str], Path],
) -> HelmReleaseSpec:
    """Resolve chart source, repository URL, and substituted values for one HelmRelease."""
    meta, spec = hr_doc.get("metadata", {}), hr_doc.get("spec", {})
    hr_name, hr_ns = str(meta["name"]), str(meta.get("namespace") or "default")
    target_ns, release_name = str(spec.get("targetNamespace") or hr_ns), str(spec.get("releaseName") or hr_name)
    chart_block, chart_ref = spec.get("chart"), spec.get("chartRef")
    if (chart_block is None) == (chart_ref is None):
        raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: set exactly one of spec.chart or spec.chartRef")

    repo: RepoSpec | None = None
    version: str | None = None
    if chart_ref is not None:
        src_kind, src_name, src_ns = str(chart_ref["kind"]), str(chart_ref["name"]), str(chart_ref.get("namespace") or hr_ns)
        if src_kind != "ExternalArtifact":
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported chartRef kind {src_kind}")
        if (src_ns, src_name) not in chart_artifacts:
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing chart ExternalArtifact {src_ns}/{src_name}")
        chart = str(chart_artifacts[(src_ns, src_name)])
    else:
        chart_spec = chart_block["spec"]
        chart = str(chart_spec["chart"])
        version = str(chart_spec["version"]) if chart_spec.get("version") is not None else None
        src_ref = chart_spec["sourceRef"]
        src_kind, src_name, src_ns = str(src_ref["kind"]), str(src_ref["name"]), str(src_ref.get("namespace") or hr_ns)
        if src_kind == "HelmRepository":
            if (repo := repos.get((src_ns, src_name))) is None:
                raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing HelmRepository {src_ns}/{src_name}")
        elif src_kind != "GitRepository":
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported sourceRef kind {src_kind}")

    values_yamls: list[str] = []
    for vf in spec.get("valuesFrom") or []:
        if vf.get("kind") == "Secret":
            # Runtime Secrets (for example Tailscale credentials) live in OpenBao/ESO, not Git.
            continue
        if vf.get("kind") != "ConfigMap":
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported valuesFrom kind {vf.get('kind')}")
        cm_name, cm_key = str(vf["name"]), str(vf.get("valuesKey") or "values.yaml")
        cm_entry = cms.get((hr_ns, cm_name)) or cms.get((target_ns, cm_name))
        if cm_entry is None or cm_key not in cm_entry.data:
            if vf.get("optional"):
                continue
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing ConfigMap {cm_name}[{cm_key!r}]")
        values_yamls.append(substitute_vars(cm_entry.data[cm_key], cm_entry.subs, cm_entry.substitute_enabled))

    if spec.get("values"):
        values_yamls.append(yaml.safe_dump(spec["values"], sort_keys=False))

    return HelmReleaseSpec(cluster, ks_name, hr_name, hr_ns, release_name, target_ns, src_kind, chart, version, repo, tuple(values_yamls))


def _walk_flux_dir(
    scope: str,
    dir_path: Path,
    state: ClusterFluxState,
    inherited_repos: dict[tuple[str, str], RepoSpec],
    inherited_charts: dict[tuple[str, str], Path],
    cache: dict[Path, str],
    visited: set[Path],
    active: set[Path],
) -> None:
    """Single-pass recursive loader collecting DAG nodes, ArtifactGenerators, and HelmReleases."""
    resolved = dir_path.resolve()
    if resolved in visited:
        return
    if resolved in active:
        state.errors.append(f"Flux DAG {state.name}: directory recursion loop at {resolved}")
        return

    active.add(resolved)
    repos, charts = dict(inherited_repos), dict(inherited_charts)
    flux_ks, ag_docs = [], []
    try:
        for doc in yaml.safe_load_all(kustomize_build(resolved, cache)):
            if not isinstance(doc, dict):
                continue
            api_ver, kind = str(doc.get("apiVersion", "")), doc.get("kind")
            if kind == "HelmRepository":
                _record_helm_repository(doc, repos)
            elif kind == "ArtifactGenerator" and api_ver.startswith(FLUX_AG_PREFIX):
                ag_docs.append(doc)
            elif kind == "Kustomization" and api_ver.startswith(FLUX_KS_PREFIX):
                flux_ks.append(doc)

        _check_ks_patch_overrides(resolved, state.name, flux_ks, state.errors)

        if ag_docs:
            state.ag_count += len(ag_docs)
            root_arts, root_charts = _expand_artifact_generators(state.name, ag_docs, state.errors)
            state.artifact_dirs.update(root_arts)
            charts.update(root_charts)

        cms: dict[tuple[str, str], ConfigMapEntry] = {}
        pending_hrs: list[tuple[str, dict]] = []
        for ks in flux_ks:
            meta, spec = ks.get("metadata") or {}, ks.get("spec") or {}
            ns, ks_name = str(meta.get("namespace") or "flux-system"), str(meta["name"])
            deps = [(str(d.get("namespace") or ns), str(d["name"])) for d in (spec.get("dependsOn") or []) if isinstance(d, dict) and d.get("name")]
            if (ns, ks_name) in state.dag_nodes:
                state.errors.append(f"Flux DAG {state.name}: duplicate Kustomization {ns}/{ks_name}")
            else:
                state.dag_nodes[(ns, ks_name)] = deps
            if not (raw_path := spec.get("path")):
                state.errors.append(f"Flux DAG {state.name}: {ns}/{ks_name} is missing spec.path")
                continue
            ks_dir = resolve_ks_dir(str(raw_path))
            if not (ks_dir.is_dir() and (ks_dir / "kustomization.yaml").is_file()):
                state.errors.append(f"Flux DAG {state.name}: {ns}/{ks_name} path missing kustomization.yaml: {raw_path}")
                continue
            state.kustomizations.append((ks_dir, ks))

            subs = {str(k): str(v) for k, v in (spec.get("postBuild", {}).get("substitute") or {}).items()}
            docs = [d for d in yaml.safe_load_all(kustomize_build(ks_dir, cache)) if isinstance(d, dict)]
            if any(d.get("kind") == "Kustomization" and str(d.get("apiVersion", "")).startswith(FLUX_KS_PREFIX) for d in docs):
                _walk_flux_dir(f"{scope}/{ks_name}", ks_dir, state, repos, charts, cache, visited, active)
                continue
            if ks_dir in visited:
                continue
            visited.add(ks_dir)

            for doc in docs:
                kind, dm = doc.get("kind"), doc.get("metadata") or {}
                if kind == "HelmRepository":
                    _record_helm_repository(doc, repos)
                elif kind == "ConfigMap":
                    sub_on = (dm.get("annotations") or {}).get("kustomize.toolkit.fluxcd.io/substitute") != "disabled"
                    cms[(str(dm.get("namespace") or "default"), str(dm["name"]))] = ConfigMapEntry({str(k): str(v) for k, v in (doc.get("data") or {}).items()}, subs, sub_on)
                elif kind == "HelmRelease":
                    pending_hrs.append((ks_name, doc))

        state.releases.extend(_resolve_helm_release(scope, ks_name, hr, cms, repos, charts) for ks_name, hr in pending_hrs)
    finally:
        active.remove(resolved)
        visited.add(resolved)


KS_PATCH_GUARDED_FIELDS = ("interval", "retryInterval", "serviceAccountName", "prune", "wait", "timeout")


def _check_ks_patch_overrides(dir_path: Path, cluster: str, rendered_ks: list[dict], errors: list[str]) -> None:
    """Fail if cluster-level Kustomize patches silently overwrite an explicit field in a raw Flux Kustomization."""
    rendered_by_key = {
        (str((d.get("metadata") or {}).get("namespace") or "flux-system"), str((d.get("metadata") or {}).get("name") or "")): d
        for d in rendered_ks
    }
    for path in sorted(dir_path.glob("*.yaml")):
        if path.name == "kustomization.yaml":
            continue
        for raw in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if not (isinstance(raw, dict) and raw.get("kind") == "Kustomization" and str(raw.get("apiVersion", "")).startswith(FLUX_KS_PREFIX)):
                continue
            rm, rspec = raw.get("metadata") or {}, raw.get("spec") or {}
            key = (str(rm.get("namespace") or "flux-system"), str(rm.get("name") or ""))
            rendered = rendered_by_key.get(key)
            if not rendered:
                continue
            kspec = rendered.get("spec") or {}
            for field in KS_PATCH_GUARDED_FIELDS:
                if field in rspec and kspec.get(field) != rspec[field]:
                    errors.append(
                        f"Flux KS {cluster}/{key[0]}/{key[1]} ({path.name}): explicit spec.{field}={rspec[field]!r} "
                        f"was overwritten to {kspec.get(field)!r} by kustomization.yaml patch (missing opt-out annotation?)"
                    )


def load_flux_clusters(root: Path, cache: dict[Path, str]) -> list[ClusterFluxState]:
    """Load Flux DAG, ArtifactGenerators, Kustomizations, and HelmReleases once per cluster."""
    states: list[ClusterFluxState] = []
    for entry in sorted((root / "clusters").iterdir()):
        if entry.is_dir() and (entry / "kustomization.yaml").exists():
            state = ClusterFluxState(entry.name, {}, [], {}, 0, [], [])
            _walk_flux_dir(entry.name, entry, state, {}, {}, cache, set(), set())
            states.append(state)
    return states


def _collect_kustomize_closure(ks_dir: Path, visited: set[Path] | None = None) -> set[Path]:
    """Recursively collect resolved local files referenced by a Kustomize directory."""
    visited = visited if visited is not None else set()
    resolved = ks_dir.resolve()
    kfile = next((resolved / n for n in ("kustomization.yaml", "kustomization.yml", "Kustomization") if (resolved / n).is_file()), None)
    if resolved in visited or kfile is None:
        return set()
    visited.add(resolved)
    files, doc = {kfile}, (yaml.safe_load(kfile.read_text(encoding="utf-8")) or {})

    def _add(ref: str) -> None:
        if ref and "://" not in ref:
            target = (resolved / ref).resolve()
            files.update(_collect_kustomize_closure(target, visited) if target.is_dir() else ({target} if target.is_file() else set()))

    for key in ("resources", "bases", "components", "crds", "configurations", "generators", "transformers", "validators", "patches", "patchesJson6902", "patchesStrategicMerge", "replacements"):
        for item in doc.get(key) or []:
            _add(item["path"] if isinstance(item, dict) and isinstance(item.get("path"), str) else item if isinstance(item, str) else "")
            if isinstance(item, dict) and isinstance(src := item.get("source"), dict) and isinstance(src.get("path"), str):
                _add(src["path"])
    for item in (doc.get("configMapGenerator") or []) + (doc.get("secretGenerator") or []):
        if isinstance(item, dict):
            for e in (item.get("files") or []):
                if isinstance(e, str):
                    _add(e.split("=", 1)[-1])
            for e in (item.get("envs") or []) + ([item["env"]] if isinstance(item.get("env"), str) else []):
                if isinstance(e, str):
                    _add(e)
    for hc in doc.get("helmCharts") or []:
        if isinstance(hc, dict):
            for vf in ([hc["valuesFile"]] if isinstance(hc.get("valuesFile"), str) else []) + list(hc.get("additionalValuesFiles") or []):
                if isinstance(vf, str):
                    _add(vf)
    return files


def _find_dag_cycles(cluster: str, nodes: dict[tuple[str, str], list[tuple[str, str]]]) -> list[str]:
    """Detect directed cycles in a cluster's Flux Kustomization dependsOn graph via 3-color DFS."""
    state: dict[tuple[str, str], int] = {}
    stack: list[tuple[str, str]] = []
    seen_cycles: set[tuple[tuple[str, str], ...]] = set()
    errors: list[str] = []

    def _visit(node: tuple[str, str]) -> None:
        state[node] = 1
        stack.append(node)
        for dep in nodes.get(node, ()):
            if dep not in nodes:
                continue
            dep_state = state.get(dep, 0)
            if dep_state == 1:
                cycle = stack[stack.index(dep) :] + [dep]
                core = cycle[:-1]
                min_idx = min(range(len(core)), key=core.__getitem__)
                sig = tuple(core[min_idx:] + core[:min_idx])
                if sig not in seen_cycles:
                    seen_cycles.add(sig)
                    errors.append(f"Flux DAG {cluster}: dependency cycle {' -> '.join(f'{n}/{k}' for n, k in cycle)}")
            elif dep_state == 0:
                _visit(dep)
        stack.pop()
        state[node] = 2

    for node in sorted(nodes):
        if state.get(node, 0) == 0:
            _visit(node)
    return errors


def validate_flux_clusters(states: list[ClusterFluxState]) -> list[str]:
    """Verify Flux dependsOn DAGs, ExternalArtifact references, and Kustomize file closures."""
    errors: list[str] = []
    total_ks = total_ags = total_artifacts = total_closures = 0
    for st in states:
        errors.extend(st.errors)
        total_ks += len(st.dag_nodes)
        total_ags += st.ag_count
        total_artifacts += len(st.artifact_dirs)
        for (ns, name), deps in sorted(st.dag_nodes.items()):
            for dep_ns, dep_name in deps:
                if (dep_ns, dep_name) not in st.dag_nodes:
                    errors.append(f"Flux DAG {st.name}: {ns}/{name} dependsOn missing Kustomization {dep_ns}/{dep_name}")
        errors.extend(_find_dag_cycles(st.name, st.dag_nodes))

        for ks_dir, ks in st.kustomizations:
            meta, spec = ks.get("metadata") or {}, ks.get("spec") or {}
            ks_ns, ks_name = str(meta.get("namespace") or "flux-system"), str(meta["name"])
            sref = spec.get("sourceRef") or {}
            if sref.get("kind") != "ExternalArtifact":
                errors.append(f"Flux KS {st.name}/{ks_ns}/{ks_name}: expected ExternalArtifact sourceRef, got {sref.get('kind')!r}")
                continue
            src_ns, src_name = str(sref.get("namespace") or ks_ns), str(sref.get("name") or "")
            if (allowed := st.artifact_dirs.get((src_ns, src_name))) is None:
                errors.append(f"Flux KS {st.name}/{ks_ns}/{ks_name}: missing ExternalArtifact {src_ns}/{src_name}")
                continue
            closure = _collect_kustomize_closure(ks_dir)
            outside = sorted(str(f) for f in closure if not any(f.is_relative_to(d) for d in allowed))
            if not closure or outside:
                errors.append(f"Flux KS {st.name}/{ks_ns}/{ks_name}: closure outside {src_ns}/{src_name}: {', '.join(outside[:3]) or 'empty'}")
            else:
                total_closures += 1

    print(f"Verified Flux dependsOn DAG ({total_ks} Kustomizations across {len(states)} clusters)")
    print(f"Verified ArtifactGenerators ({total_ags} generators, {total_artifacts} ExternalArtifacts, {total_closures} Kustomization closures)")
    return errors


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge YAML mapping dicts to approximate Helm's value coalescing."""
    for key, val in override.items():
        if isinstance(base.get(key), dict) and isinstance(val, dict):
            _deep_merge(base[key], val)
        else:
            base[key] = val
    return base


def _lookup_dotted(values: dict[str, Any], path: str) -> Any:
    """Resolve a dotted Helm value path such as crds.enabled, returning None if absent."""
    cur: Any = values
    for part in path.strip().split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _disabled_subcharts(chart_files: list[tuple[tuple[str, ...], bytes]], override_config: dict[str, Any]) -> set[str]:
    """Identify subchart directory names under charts/ disabled by Chart.yaml condition or tags."""
    root_files = {parts[0]: data for parts, data in chart_files if len(parts) == 1}
    chart_raw = root_files.get("Chart.yaml")
    if not chart_raw:
        return set()
    chart_meta = yaml.safe_load(chart_raw) or {}
    deps = chart_meta.get("dependencies") if isinstance(chart_meta, dict) else None
    if not isinstance(deps, list):
        return set()

    merged_values: dict[str, Any] = {}
    values_raw = root_files.get("values.yaml")
    if values_raw:
        parsed = yaml.safe_load(values_raw)
        if isinstance(parsed, dict):
            merged_values = copy.deepcopy(parsed)
    _deep_merge(merged_values, copy.deepcopy(override_config))

    disabled: set[str] = set()
    tags_map = merged_values.get("tags") if isinstance(merged_values.get("tags"), dict) else {}
    for dep in deps:
        if not isinstance(dep, dict) or not dep.get("name"):
            continue
        enabled: bool | None = None
        if dep.get("condition"):
            for cond_path in str(dep["condition"]).split(","):
                val = _lookup_dotted(merged_values, cond_path)
                if isinstance(val, bool):
                    enabled = val
                    break
        if enabled is None and isinstance(dep.get("tags"), list) and tags_map:
            tag_bools = [tags_map[t] for t in dep["tags"] if isinstance(tags_map.get(t), bool)]
            if tag_bools:
                enabled = any(tag_bools)
        if enabled is False:
            disabled.add(str(dep["name"]))
            if dep.get("alias"):
                disabled.add(str(dep["alias"]))
    return disabled


def _iter_chart_files(chart_ref: Path) -> list[tuple[tuple[str, ...], bytes]]:
    """Load chart files as relative path tuples and raw bytes from a .tgz archive or directory."""
    entries: list[tuple[tuple[str, ...], bytes]] = []
    if chart_ref.is_file():
        with tarfile.open(chart_ref, "r:gz") as tf:
            for member in sorted((m for m in tf.getmembers() if m.isfile()), key=lambda m: m.name):
                handle = tf.extractfile(member)
                if handle is not None:
                    parts = Path(member.name).parts
                    rel_parts = parts[1:] if len(parts) > 1 else parts
                    entries.append((rel_parts, handle.read()))
        return entries

    for path in sorted(chart_ref.rglob("*")):
        if not path.is_file() or any(part in (".git", "__pycache__") for part in path.parts):
            continue
        entries.append((path.relative_to(chart_ref).parts, path.read_bytes()))
    return entries


def estimate_helm_secret_bytes(hr: HelmReleaseSpec, chart_ref: Path, rendered_manifest: str) -> int:
    """Estimate Helm v3 Secret data['release'] byte size via gzip + base64 release encoding."""
    config: dict[str, Any] = {}
    for content in hr.values_yamls:
        parsed = yaml.safe_load(content)
        if isinstance(parsed, dict):
            _deep_merge(config, parsed)
    raw_entries = _iter_chart_files(chart_ref)
    disabled = _disabled_subcharts(raw_entries, config)
    encoded_files = [
        {"name": "/".join(parts), "data": base64.b64encode(raw).decode("ascii")}
        for parts, raw in raw_entries
        if not (len(parts) >= 2 and parts[0] == "charts" and parts[1] in disabled)
    ]
    payload = {
        "name": hr.release_name,
        "namespace": hr.target_namespace,
        "version": 1,
        "manifest": rendered_manifest,
        "config": config,
        "chart": {"files": encoded_files},
    }
    raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return len(base64.b64encode(gzip.compress(raw_json, compresslevel=6)))


def check_helm_secret_budget(hr: HelmReleaseSpec, chart_ref: Path, rendered_manifest: str) -> None:
    """Fail when a Helm release release Secret would approach Kubernetes's 1 MiB Secret limit."""
    estimated = estimate_helm_secret_bytes(hr, chart_ref, rendered_manifest)
    if estimated > MAX_HELM_SECRET_BYTES:
        raise RuntimeError(
            f"Estimated Helm v3 release Secret size {estimated} bytes exceeds {MAX_HELM_SECRET_BYTES} bytes "
            f"(1 MiB etcd Secret limit); apply large CRD charts via Flux Kustomization SSA instead"
        )


def render_helm_release(hr: HelmReleaseSpec, chart_ref: Path) -> str:
    """Run helm template against a local chart or downloaded .tgz with resolved values."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        cmd = ["helm", "template", hr.release_name, str(chart_ref), "--namespace", hr.target_namespace]
        for idx, content in enumerate(hr.values_yamls):
            val_file = tmp / f"values-{idx}.yaml"
            val_file.write_text(content, encoding="utf-8")
            cmd.extend(["-f", str(val_file)])
        out = run_cmd(cmd)
        if not out.strip():
            raise RuntimeError(f"Empty helm template output for {hr.label}")
        return out


def _resolve_argo_value_file(raw_vf: str, src_dir: Path, refs: dict[str, Path], repo_root: Path) -> Path:
    """Resolve an ArgoCD Helm valueFile entry using $ref aliases or source-relative paths."""
    vf = raw_vf.strip()
    if not vf:
        raise ValueError("empty valueFile entry")
    if vf.startswith("$"):
        ref_name, sep, subpath = vf[1:].partition("/")
        if not sep or ref_name not in refs or not subpath.strip("/"):
            raise ValueError(f"unknown or invalid valueFile ref {vf!r}")
        ref_root = refs[ref_name]
        resolved = (ref_root / subpath.lstrip("/")).resolve()
        if not resolved.is_relative_to(ref_root) or not resolved.is_file():
            raise ValueError(f"missing valueFile {vf!r}")
        return resolved
    resolved = (src_dir / vf).resolve()
    if not resolved.is_relative_to(repo_root) or not resolved.is_file():
        raise ValueError(f"missing relative valueFile {vf!r}")
    return resolved


def validate_argocd_apps(root: Path, cache: dict[Path, str], jobs: int) -> list[str]:
    """Validate ArgoCD multi-source Helm Applications with schema-enforced helm template."""
    apps_root = root / "components" / "apps"
    if not apps_root.is_dir():
        return []

    repo_root = root.resolve().parent
    errors: list[str] = []
    seen_apps: set[tuple[str, str]] = set()
    multi_apps = 0
    releases: list[tuple[str, str, str, Path, tuple[str, ...]]] = []

    app_dirs = sorted(d for d in find_kustomization_dirs(root) if d.resolve().is_relative_to(apps_root.resolve()))
    for d in app_dirs:
        try:
            rendered_app = kustomize_build(d, cache)
        except Exception as exc:
            errors.append(f"ArgoCD kustomize {d.relative_to(root)}: {exc}")
            continue
        for doc in yaml.safe_load_all(rendered_app):
            if not isinstance(doc, dict) or doc.get("kind") != "Application":
                continue
            if not str(doc.get("apiVersion") or "").startswith("argoproj.io/"):
                continue
            meta = doc.get("metadata") or {}
            app_ns = str(meta.get("namespace") or "argocd")
            app_name = str(meta.get("name") or "")
            if not app_name or (app_ns, app_name) in seen_apps:
                continue
            seen_apps.add((app_ns, app_name))
            spec = doc.get("spec") or {}
            sources = spec.get("sources")
            if not isinstance(sources, list) or not sources:
                continue

            multi_apps += 1
            app_label = f"{app_ns}/{app_name}"
            dest_ns = str((spec.get("destination") or {}).get("namespace") or "default")

            repo_revs: dict[str, set[str]] = {}
            refs: dict[str, Path] = {}
            for src in sources:
                if not isinstance(src, dict):
                    continue
                repo_url = str(src.get("repoURL") or "").strip()
                if repo_url:
                    repo_revs.setdefault(repo_url, set()).add(str(src.get("targetRevision") or "").strip())
                if "homelab/homelab" in repo_url and src.get("ref"):
                    refs[str(src["ref"]).strip()] = repo_root
            for repo_url, revs in sorted(repo_revs.items()):
                if len(revs) > 1:
                    errors.append(
                        f"ArgoCD Application {app_label}: mismatched targetRevision for {repo_url}: {', '.join(sorted(revs))}"
                    )

            for src in sources:
                if not isinstance(src, dict):
                    continue
                repo_url = str(src.get("repoURL") or "")
                if "homelab/homelab" not in repo_url:
                    continue
                raw_path = str(src.get("path") or "").strip()
                if not raw_path:
                    continue
                src_dir = (repo_root / raw_path.lstrip("./")).resolve()
                if not src_dir.is_relative_to(repo_root) or not src_dir.is_dir():
                    errors.append(f"ArgoCD Application {app_label}: missing source path {raw_path}")
                    continue
                helm_cfg = src.get("helm")
                is_chart = (src_dir / "Chart.yaml").is_file() or helm_cfg is not None
                if is_chart:
                    if not (src_dir / "Chart.yaml").is_file():
                        errors.append(f"ArgoCD Application {app_label}: missing Chart.yaml in {raw_path}")
                        continue
                    helm_dict = helm_cfg if isinstance(helm_cfg, dict) else {}
                    rel_name = str(helm_dict.get("releaseName") or app_name)
                    val_texts: list[str] = []
                    vf_ok = True
                    for raw_vf in helm_dict.get("valueFiles") or []:
                        try:
                            resolved_vf = _resolve_argo_value_file(str(raw_vf), src_dir, refs, repo_root)
                            val_texts.append(resolved_vf.read_text(encoding="utf-8"))
                        except ValueError as exc:
                            errors.append(f"ArgoCD Application {app_label} release {rel_name}: {exc}")
                            vf_ok = False
                    if isinstance(helm_dict.get("values"), str) and helm_dict["values"].strip():
                        val_texts.append(helm_dict["values"])
                    if isinstance(helm_dict.get("valuesObject"), dict):
                        val_texts.append(yaml.safe_dump(helm_dict["valuesObject"], sort_keys=False))
                    if vf_ok:
                        releases.append((f"{app_label}/{rel_name}", rel_name, dest_ns, src_dir, tuple(val_texts)))
                elif not any((src_dir / n).is_file() for n in ("kustomization.yaml", "kustomization.yml", "Kustomization")):
                    errors.append(f"ArgoCD Application {app_label}: source path {raw_path} lacks Chart.yaml or kustomization.yaml")

    def _check_argo_helm(item: tuple[str, str, str, Path, tuple[str, ...]]) -> None:
        label, rel_name, dest_ns, chart_dir, val_texts = item
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            cmd = ["helm", "template", rel_name, str(chart_dir), "--namespace", dest_ns]
            for idx, txt in enumerate(val_texts):
                vf = tmp / f"values-{idx}.yaml"
                vf.write_text(txt, encoding="utf-8")
                cmd.extend(["-f", str(vf)])
            out = run_cmd(cmd, cwd=root)
            if not out.strip():
                raise RuntimeError(f"Empty helm template output for ArgoCD {label}")

    errors.extend(run_parallel(releases, _check_argo_helm, lambda item: f"ArgoCD Helm {item[0]}", jobs))
    print(f"Templated ArgoCD multi-source Helm apps ({len(releases)} releases across {multi_apps} applications)")
    return errors


def lint_static(
    root: Path,
    cache: dict[Path, str],
    jobs: int,
    flux_states: list[ClusterFluxState] | None = None,
    run_rightsizing: bool = True,
) -> list[str]:
    """Run offline YAML, JSON, Python, Kustomize, local chart, and CNI JSON checks."""
    errors: list[str] = []
    checks = [
        ("YAML", find_files(root, SCAN_ROOTS, ("*.yaml", "*.yml"), exclude_part="templates"), lambda p: list(yaml.safe_load_all(p.read_text(encoding="utf-8")))),
        ("JSON", find_files(root, (*SCAN_ROOTS, "scripts"), ("*.json",)), lambda p: json.loads(p.read_text(encoding="utf-8"))),
        ("Python", find_files(root, ("scripts", *SCAN_ROOTS), ("*.py",), exclude_part="__pycache__"), lambda p: compile(p.read_text(encoding="utf-8"), str(p.relative_to(root)), "exec")),
    ]
    for kind, paths, validator in checks:
        for path in paths:
            try:
                validator(path)
            except Exception as exc:
                errors.append(f"{kind} {path.relative_to(root)}: {exc}")
        print(f"Verified {kind} syntax ({len(paths)} files)")

    canonical_ca = REPO_ROOT / "ca-cert" / "root" / "ca.crt"
    ca_copies = find_files(root, SCAN_ROOTS, ("homelab-root-ca.crt",))
    expected_ca = canonical_ca.read_bytes()
    for ca_copy in ca_copies:
        if ca_copy.read_bytes() != expected_ca:
            errors.append(f"CA drift {ca_copy.relative_to(root)}: differs from ca-cert/root/ca.crt")
    print(f"Verified Homelab Root CA copies ({len(ca_copies)} files)")

    kust_dirs = find_kustomization_dirs(root)
    kust_errors = run_parallel(
        kust_dirs,
        lambda d: list(yaml.safe_load_all(kustomize_build(d, cache))) and None,
        lambda d: f"kustomize {d.relative_to(root)}",
        jobs,
    )
    errors.extend(kust_errors)
    print(f"Rendered Kustomize overlays ({len(kust_dirs)} directories)")

    chart_dirs = sorted(p.parent for p in find_files(root, ("charts", *SCAN_ROOTS), ("Chart.yaml",)))
    errors.extend(run_parallel(chart_dirs, lambda d: run_cmd(["helm", "lint", str(d)]) and None, lambda d: f"helm lint {d.relative_to(root)}", jobs))
    print(f"Linted local Helm charts ({len(chart_dirs)} charts)")

    if not kust_errors:
        states = load_flux_clusters(root, cache) if flux_states is None or not flux_states else flux_states
        if flux_states is not None and not flux_states:
            flux_states.extend(states)
        errors.extend(validate_flux_clusters(states))
        local_hrs = [hr for st in states for hr in st.releases if hr.source_kind in ("GitRepository", "ExternalArtifact")]

        def _check_local(hr: HelmReleaseSpec) -> None:
            chart_path = Path(hr.chart).resolve() if hr.source_kind == "ExternalArtifact" else (REPO_ROOT / hr.chart.lstrip("./")).resolve()
            if not (chart_path / "Chart.yaml").is_file():
                raise FileNotFoundError(f"Local chart not found: {chart_path}")
            rendered = render_helm_release(hr, chart_path)
            check_helm_secret_budget(hr, chart_path, rendered)

        errors.extend(run_parallel(local_hrs, _check_local, lambda hr: f"local HelmRelease {hr.label}", jobs))
        print(f"Templated local HelmReleases + Secret budget ({len(local_hrs)} releases)")
        errors.extend(validate_argocd_apps(root, cache, jobs))

    if not errors and run_rightsizing:
        cache_dir = get_charts_cache_dir()
        errors.extend(
            lint_rightsizing_coverage(
                root,
                charts_dir=cache_dir if cache_dir.is_dir() else None,
                skip_remote_helm=True,
                jobs=jobs,
            )
        )

    return errors


def get_charts_cache_dir() -> Path:
    """Return persistent directory for cached remote Helm chart archives."""
    raw = os.environ.get("RIGHTSIZING_CHARTS_CACHE", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".cache" / "homelab-helm-charts"


def cached_chart_path(cache_dir: Path, chart_name: str, version: str) -> Path:
    """Return canonical cached .tgz path matching rightsizing-bot lookup rules."""
    safe_name = chart_name.strip().replace("/", "_").replace(":", "_")
    safe_ver = version.strip().lstrip("v").replace("/", "_").replace("+", "_")
    return cache_dir / f"{safe_name}-{safe_ver}.tgz"


def detect_container_runtime() -> str:
    """Return podman or docker CLI executable path, raising RuntimeError if absent."""
    for candidate in ("podman", "docker"):
        found = shutil.which(candidate)
        if found:
            return found
    raise RuntimeError("Container runtime not found: install podman or docker for rightsizing-bot lint")


def _split_oci_ref(image: str) -> tuple[str, str, str]:
    """Split registry host, repository name, and tag or digest from an OCI image ref."""
    if "/" not in image:
        raise ValueError(f"OCI image ref must include registry and repository: {image}")
    registry, rest = image.split("/", 1)
    if "@" in rest:
        repo, ref = rest.split("@", 1)
    elif ":" in rest.rsplit("/", 1)[-1]:
        repo, ref = rest.rsplit(":", 1)
    else:
        repo, ref = rest, "latest"
    return registry, repo, ref


def read_oci_auth(registry: str, auth_paths: Iterable[Path] | None = None) -> str | None:
    """Look up Basic authorization header for registry from container or docker auth configs."""
    if auth_paths is None:
        auth_paths = (
            Path.home() / ".config" / "containers" / "auth.json",
            Path.home() / ".docker" / "config.json",
        )
    norm_reg = registry.split("://")[-1].rstrip("/")
    cred_helpers: list[str] = []
    for cfg_path in auth_paths:
        if not cfg_path.is_file():
            continue
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        auths = data.get("auths") if isinstance(data, dict) else None
        if isinstance(auths, dict):
            for key, entry in auths.items():
                if not isinstance(entry, dict):
                    continue
                norm_key = str(key).split("://")[-1].split("/", 1)[0].rstrip("/")
                if norm_key == norm_reg:
                    raw_auth = str(entry.get("auth") or "").strip()
                    if raw_auth:
                        return f"Basic {raw_auth}"
                    user = str(entry.get("username") or "").strip()
                    pw = str(entry.get("password") or "")
                    if user and pw:
                        tok = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
                        return f"Basic {tok}"
        helpers_map = data.get("credHelpers") if isinstance(data, dict) else None
        if isinstance(helpers_map, dict) and helpers_map.get(norm_reg):
            cred_helpers.append(str(helpers_map[norm_reg]))
        store = data.get("credsStore") if isinstance(data, dict) else None
        if store:
            cred_helpers.append(str(store))

    for helper in cred_helpers:
        exe = shutil.which(f"docker-credential-{helper}")
        if not exe:
            continue
        proc = subprocess.run([exe, "get"], input=norm_reg, text=True, capture_output=True)
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                creds = json.loads(proc.stdout)
                user = str(creds.get("Username") or "").strip()
                pw = str(creds.get("Secret") or "")
                if user and pw:
                    tok = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
                    return f"Basic {tok}"
            except Exception:
                continue
    return None


class _SameOriginAuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strip Authorization when following cross-origin blob storage redirects."""

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> urllib.request.Request | None:
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        old_host = urllib.parse.urlsplit(req.full_url).netloc
        new_host = urllib.parse.urlsplit(newurl).netloc
        if old_host != new_host:
            redirected.headers.pop("Authorization", None)
            redirected.unredirected_hdrs.pop("Authorization", None)
        return redirected


def _parse_bearer_challenge(header_val: str) -> dict[str, str]:
    return {k.lower(): v for k, v in re.findall(r'(\w+)="([^"]*)"', header_val or "")}


def _target_oci_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "arm64"
    if machine in ("x86_64", "amd64"):
        return "amd64"
    return machine


def _oci_get_bytes(
    opener: urllib.request.OpenerDirector,
    url: str,
    accept: str,
    registry_auth: str | None,
    token_cache: dict[tuple[str, str, str], str],
) -> tuple[bytes, dict[str, str]]:
    headers = {"Accept": accept}
    req = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(req, timeout=60) as resp:
            return resp.read(), {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise
        chal = _parse_bearer_challenge(exc.headers.get("WWW-Authenticate", ""))
        realm = chal.get("realm")
        if not realm:
            raise
        service = chal.get("service", "")
        scope = chal.get("scope", "")
        cache_key = (realm, service, scope)
        bearer = token_cache.get(cache_key)
        if not bearer:
            query_items = []
            if service:
                query_items.append(("service", service))
            if scope:
                query_items.append(("scope", scope))
            tok_url = realm
            if query_items:
                sep = "&" if "?" in realm else "?"
                tok_url = f"{realm}{sep}{urllib.parse.urlencode(query_items)}"
            tok_headers = {"Accept": "application/json"}
            if registry_auth:
                tok_headers["Authorization"] = registry_auth
            tok_req = urllib.request.Request(tok_url, headers=tok_headers)
            with opener.open(tok_req, timeout=30) as tok_resp:
                tok_data = json.loads(tok_resp.read().decode("utf-8"))
            bearer = str(tok_data.get("token") or tok_data.get("access_token") or "")
            if not bearer:
                raise RuntimeError(f"OCI registry token endpoint returned empty token for {url}")
            token_cache[cache_key] = bearer

        retry_headers = {"Accept": accept, "Authorization": f"Bearer {bearer}"}
        retry_req = urllib.request.Request(url, headers=retry_headers)
        with opener.open(retry_req, timeout=60) as resp:
            return resp.read(), {k.lower(): v for k, v in resp.headers.items()}


def pull_oci_image_stdlib(runtime: str, image: str, ca_file: Path) -> None:
    """Pull an OCI image directly from the host network via IPv6 and load it into runtime."""
    registry, repo, ref = _split_oci_ref(image)
    registry_auth = read_oci_auth(registry)
    ssl_ctx = ssl.create_default_context()
    if ca_file.is_file():
        ssl_ctx.load_verify_locations(cafile=str(ca_file))
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl_ctx),
        _SameOriginAuthRedirectHandler(),
    )
    token_cache: dict[tuple[str, str, str], str] = {}

    manifest_accept = ", ".join([
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ])
    base_url = f"https://{registry}/v2/{repo}"
    raw_manifest, _ = _oci_get_bytes(opener, f"{base_url}/manifests/{ref}", manifest_accept, registry_auth, token_cache)
    manifest = json.loads(raw_manifest.decode("utf-8"))

    if isinstance(manifest.get("manifests"), list):
        want_arch = _target_oci_arch()
        chosen_digest = None
        for item in manifest["manifests"]:
            plat = item.get("platform") or {}
            if plat.get("os") == "linux" and plat.get("architecture") == want_arch:
                chosen_digest = item.get("digest")
                break
        if not chosen_digest:
            raise RuntimeError(f"No linux/{want_arch} manifest in {image}")
        single_accept = "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
        raw_manifest, _ = _oci_get_bytes(opener, f"{base_url}/manifests/{chosen_digest}", single_accept, registry_auth, token_cache)
        manifest = json.loads(raw_manifest.decode("utf-8"))

    cfg_desc = manifest.get("config") or {}
    cfg_digest = str(cfg_desc.get("digest") or "")
    layers = manifest.get("layers") or []
    if not cfg_digest or not layers:
        raise RuntimeError(f"Incomplete OCI manifest for {image}")

    cfg_bytes, _ = _oci_get_bytes(opener, f"{base_url}/blobs/{cfg_digest}", "application/octet-stream", registry_auth, token_cache)
    cfg_hex = hashlib.sha256(cfg_bytes).hexdigest()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        archive_path = tmp / "image.tar"
        layer_names: list[str] = []
        with tarfile.open(archive_path, "w") as tf:
            cfg_rel = f"{cfg_hex}.json"
            cfg_info = tarfile.TarInfo(name=cfg_rel)
            cfg_info.size = len(cfg_bytes)
            tf.addfile(cfg_info, io.BytesIO(cfg_bytes))

            for idx, layer in enumerate(layers):
                ldigest = str(layer.get("digest") or "")
                lbytes, _ = _oci_get_bytes(opener, f"{base_url}/blobs/{ldigest}", "application/octet-stream", registry_auth, token_cache)
                if lbytes[:2] == b"\x1f\x8b":
                    lbytes = gzip.decompress(lbytes)
                lrel = f"layers/{idx:02d}.tar"
                linfo = tarfile.TarInfo(name=lrel)
                linfo.size = len(lbytes)
                tf.addfile(linfo, io.BytesIO(lbytes))
                layer_names.append(lrel)

            manifest_entry = [{"Config": cfg_rel, "RepoTags": [image], "Layers": layer_names}]
            mbytes = json.dumps(manifest_entry).encode("utf-8")
            minfo = tarfile.TarInfo(name="manifest.json")
            minfo.size = len(mbytes)
            tf.addfile(minfo, io.BytesIO(mbytes))

        run_cmd([runtime, "load", "-i", str(archive_path)])


def ensure_lint_image(runtime: str, image: str, ca_file: Path) -> None:
    """Ensure the rightsizing-bot container image is present locally, falling back to IPv6 pull."""
    check = subprocess.run([runtime, "image", "inspect", image], text=True, capture_output=True)
    if check.returncode == 0:
        return
    try:
        run_cmd([runtime, "pull", image])
        return
    except RuntimeError as pull_err:
        try:
            pull_oci_image_stdlib(runtime, image, ca_file)
        except Exception as fallback_err:
            raise RuntimeError(
                f"Failed to pull {image} via {runtime} and host IPv6 fallback. "
                "Run 'task lint:harbor-login' from kubernetes/ or override RIGHTSIZING_LINT_IMAGE. "
                f"pull_err={pull_err}; fallback_err={fallback_err}"
            ) from fallback_err


# TODO: Explore native host caching or direct controller library reuse later for portability vs startup speed.
def lint_rightsizing_coverage(
    root: Path,
    charts_dir: Path | None = None,
    skip_remote_helm: bool = False,
    jobs: int = 4,
) -> list[str]:
    """Run containerized rightsizing-bot canary coverage lint against the repository."""
    image = os.environ.get("RIGHTSIZING_LINT_IMAGE", "").strip() or DEFAULT_RIGHTSIZING_IMAGE
    canonical_ca = root.parent / "ca-cert" / "root" / "ca.crt"
    try:
        runtime = detect_container_runtime()
        ensure_lint_image(runtime, image, canonical_ca)
    except RuntimeError as exc:
        return [str(exc)]

    repo_mount = root.parent.resolve()
    cmd = [
        runtime,
        "run",
        "--rm",
        "--network=none",
        "-v",
        f"{repo_mount}:/repo:ro",
    ]
    mount_charts = charts_dir is not None and charts_dir.is_dir()
    if mount_charts and charts_dir is not None:
        cmd.extend(["-v", f"{charts_dir.resolve()}:/charts:ro"])
    cmd.extend([image, "lint", "--repo", "/repo", "--jobs", str(min(max(jobs, 1), 4))])
    if mount_charts:
        cmd.extend(["--charts-dir", "/charts"])
    if skip_remote_helm:
        cmd.append("--skip-remote-helm")

    proc = subprocess.run(cmd, cwd=root, text=True, capture_output=True)
    if proc.stdout.strip():
        for line in proc.stdout.strip().splitlines():
            print(line)
    if proc.returncode != 0:
        detail_lines = [ln.strip() for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip()]
        return detail_lines or [f"rightsizing-bot lint exited with status {proc.returncode}"]
    return []


def lint_helm(
    root: Path,
    cache: dict[Path, str],
    jobs: int,
    flux_states: list[ClusterFluxState] | None = None,
    run_rightsizing: bool = True,
) -> list[str]:
    """Pull unique remote/OCI charts once and render every Flux HelmRepository release."""
    errors: list[str] = []
    states = flux_states or load_flux_clusters(root, cache)
    remote_hrs = [hr for st in states for hr in st.releases if hr.source_kind == "HelmRepository"]

    unique_charts: dict[tuple[str, str, str, str], RepoSpec] = {}
    for hr in remote_hrs:
        if hr.repo is None or not hr.version:
            errors.append(f"HelmRelease {hr.label}: missing repo or chart version")
        else:
            unique_charts[(hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)] = hr.repo
    if errors:
        return errors

    cache_dir = get_charts_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    archives: dict[tuple[str, str, str, str], Path] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        def _pull(idx_item: tuple[int, tuple[tuple[str, str, str, str], RepoSpec]]) -> None:
            idx, (key, repo) = idx_item
            _, url, chart_name, version = key
            cached = cached_chart_path(cache_dir, chart_name, version)
            if cached.is_file() and cached.stat().st_size > 0:
                archives[key] = cached
                return
            dest = tmp / f"chart-{idx}"
            dest.mkdir(parents=True, exist_ok=True)
            if repo.repo_type == "oci" or url.startswith("oci://"):
                run_cmd(["helm", "pull", f"{url.rstrip('/')}/{chart_name}", "--version", version, "--destination", str(dest)])
            else:
                run_cmd(["helm", "pull", chart_name, "--repo", url, "--version", version, "--destination", str(dest)])
            tgz = next(dest.glob("*.tgz"), None)
            if tgz is None:
                raise FileNotFoundError(f"No .tgz downloaded for {chart_name}@{version}")
            fd, tmp_cache_raw = tempfile.mkstemp(prefix=".chart-", suffix=".tgz.tmp", dir=cache_dir)
            tmp_cache = Path(tmp_cache_raw)
            try:
                os.close(fd)
                shutil.copyfile(tgz, tmp_cache)
                os.replace(tmp_cache, cached)
            except Exception:
                tmp_cache.unlink(missing_ok=True)
                raise
            archives[key] = cached

        pull_items = list(enumerate(unique_charts.items()))
        pull_errors = run_parallel(pull_items, _pull, lambda item: f"helm pull {item[1][0][2]}@{item[1][0][3]} ({item[1][0][1]})", min(jobs, 4))
        errors.extend(pull_errors)
        if pull_errors:
            return errors
        print(f"Pulled remote Helm charts ({len(archives)} unique charts)")

        def _template(hr: HelmReleaseSpec) -> None:
            assert hr.repo is not None and hr.version is not None
            chart_tgz = archives[(hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)]
            out = render_helm_release(hr, chart_tgz)
            if not any(d is not None for d in yaml.safe_load_all(out)):
                raise RuntimeError(f"No Kubernetes manifests rendered for {hr.label}")
            check_helm_secret_budget(hr, chart_tgz, out)

        errors.extend(run_parallel(remote_hrs, _template, lambda hr: f"remote HelmRelease {hr.label}", jobs))
        print(f"Templated remote HelmReleases + Secret budget ({len(remote_hrs)} releases)")

    if not errors and run_rightsizing:
        errors.extend(lint_rightsizing_coverage(root, charts_dir=cache_dir, skip_remote_helm=False, jobs=jobs))

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("static", "helm", "all"), default="all", help="Validation scope.")
    parser.add_argument("--jobs", type=int, default=8, help="Max worker threads for parallel checks.")
    parser.add_argument(
        "--skip-rightsizing",
        action="store_true",
        help="Skip the rightsizing-bot coverage container check.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run selected Kubernetes validation suite."""
    args = parse_args(argv)
    cache: dict[Path, str] = {}
    errors: list[str] = []
    states: list[ClusterFluxState] = []
    run_static_rs = args.mode == "static" and not args.skip_rightsizing
    run_helm_rs = not args.skip_rightsizing
    if args.mode in ("static", "all"):
        errors.extend(lint_static(KUBERNETES_ROOT, cache, args.jobs, states, run_rightsizing=run_static_rs))
    if args.mode in ("helm", "all"):
        errors.extend(lint_helm(KUBERNETES_ROOT, cache, args.jobs, states or None, run_rightsizing=run_helm_rs))
    if errors:
        print(f"\nFAILED ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
