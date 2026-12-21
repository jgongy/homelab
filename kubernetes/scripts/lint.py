#!/usr/bin/env python3
"""Dynamic static and Helm validation for Kubernetes manifests."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Callable, Iterable

try:
    import yaml
except ModuleNotFoundError as exc:
    venv_python = Path.home() / ".venv" / "ansible" / "bin" / "python3"
    raise SystemExit(f"PyYAML is required ({exc}). Run with: {venv_python} {__file__}") from exc

KUBERNETES_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = KUBERNETES_ROOT.parent
SCAN_ROOTS = ("platform", "tenants", "clusters")
FLUX_KS_PREFIX = "kustomize.toolkit.fluxcd.io/"
VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)(?::-(.*?))?\}")
WORKLOAD_KINDS = frozenset({"Deployment", "DaemonSet", "StatefulSet"})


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
        cache[resolved] = run_cmd(["kubectl", "kustomize", str(resolved)])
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


def _resolve_helm_release(
    cluster: str, ks_name: str, hr_doc: dict, cms: dict[tuple[str, str], ConfigMapEntry], repos: dict[tuple[str, str], RepoSpec]
) -> HelmReleaseSpec:
    """Resolve chart source, repository URL, and substituted values for one HelmRelease."""
    meta, spec = hr_doc.get("metadata", {}), hr_doc.get("spec", {})
    hr_name = str(meta["name"])
    hr_ns = str(meta.get("namespace") or "default")
    target_ns = str(spec.get("targetNamespace") or hr_ns)
    release_name = str(spec.get("releaseName") or hr_name)
    chart_spec = spec["chart"]["spec"]
    chart = str(chart_spec["chart"])
    version = str(chart_spec["version"]) if chart_spec.get("version") is not None else None
    src_ref = chart_spec["sourceRef"]
    src_kind, src_name = str(src_ref["kind"]), str(src_ref["name"])
    src_ns = str(src_ref.get("namespace") or hr_ns)

    repo: RepoSpec | None = None
    if src_kind == "HelmRepository":
        repo = repos.get((src_ns, src_name))
        if repo is None:
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing HelmRepository {src_ns}/{src_name}")
    elif src_kind != "GitRepository":
        raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported sourceRef kind {src_kind}")

    values_yamls: list[str] = []
    for vf in spec.get("valuesFrom") or []:
        kind = vf.get("kind")
        if kind == "Secret":
            # Runtime Secrets (for example Tailscale credentials) live in OpenBao/ESO, not Git.
            continue
        if kind != "ConfigMap":
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported valuesFrom kind {kind}")
        cm_name, cm_key = str(vf["name"]), str(vf.get("valuesKey") or "values.yaml")
        cm_entry = cms.get((hr_ns, cm_name)) or cms.get((target_ns, cm_name))
        if cm_entry is None:
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing valuesFrom ConfigMap {cm_name}")
        if cm_key not in cm_entry.data:
            raise ValueError(f"HelmRelease {cluster}/{ks_name}/{hr_name}: key {cm_key!r} missing in ConfigMap {cm_name}")
        values_yamls.append(substitute_vars(cm_entry.data[cm_key], cm_entry.subs, cm_entry.substitute_enabled))

    if spec.get("values"):
        values_yamls.append(yaml.safe_dump(spec["values"], sort_keys=False))

    return HelmReleaseSpec(cluster, ks_name, hr_name, hr_ns, release_name, target_ns, src_kind, chart, version, repo, tuple(values_yamls))


def _scan_flux_root(
    cluster: str, root_dir: Path, inherited_repos: dict[tuple[str, str], RepoSpec], cache: dict[Path, str], visited: set[Path]
) -> list[HelmReleaseSpec]:
    """Recursively collect HelmReleases and ConfigMaps from a Flux Kustomization tree."""
    resolved = root_dir.resolve()
    if resolved in visited:
        return []
    visited.add(resolved)

    repos = dict(inherited_repos)
    flux_ks = []
    for doc in yaml.safe_load_all(kustomize_build(resolved, cache)):
        if not isinstance(doc, dict):
            continue
        if doc.get("kind") == "HelmRepository":
            _record_helm_repository(doc, repos)
        elif doc.get("kind") == "Kustomization" and str(doc.get("apiVersion", "")).startswith(FLUX_KS_PREFIX):
            flux_ks.append(doc)

    cms: dict[tuple[str, str], ConfigMapEntry] = {}
    pending_hrs: list[tuple[str, dict]] = []
    releases: list[HelmReleaseSpec] = []

    for ks in flux_ks:
        ks_name = str(ks["metadata"]["name"])
        ks_dir = resolve_ks_dir(ks["spec"]["path"])
        subs = {str(k): str(v) for k, v in (ks.get("spec", {}).get("postBuild", {}).get("substitute") or {}).items()}
        docs = [d for d in yaml.safe_load_all(kustomize_build(ks_dir, cache)) if isinstance(d, dict)]

        if any(d.get("kind") == "Kustomization" and str(d.get("apiVersion", "")).startswith(FLUX_KS_PREFIX) for d in docs):
            releases.extend(_scan_flux_root(f"{cluster}/{ks_name}", ks_dir, repos, cache, visited))
            continue

        for doc in docs:
            kind, meta = doc.get("kind"), doc.get("metadata", {})
            ns = str(meta.get("namespace") or "default")
            if kind == "HelmRepository":
                _record_helm_repository(doc, repos)
            elif kind == "ConfigMap":
                ann = meta.get("annotations") or {}
                sub_enabled = ann.get("kustomize.toolkit.fluxcd.io/substitute") != "disabled"
                data = {str(k): str(v) for k, v in (doc.get("data") or {}).items()}
                cms[(ns, str(meta["name"]))] = ConfigMapEntry(data, subs, sub_enabled)
            elif kind == "HelmRelease":
                pending_hrs.append((ks_name, doc))

    return releases + [_resolve_helm_release(cluster, ks_name, hr, cms, repos) for ks_name, hr in pending_hrs]


def discover_flux_releases(root: Path, cache: dict[Path, str]) -> list[HelmReleaseSpec]:
    """Discover all Flux HelmReleases across top-level cluster overlays."""
    releases: list[HelmReleaseSpec] = []
    visited: set[Path] = set()
    for entry in sorted((root / "clusters").iterdir()):
        if entry.is_dir() and (entry / "kustomization.yaml").exists():
            releases.extend(_scan_flux_root(entry.name, entry, {}, cache, visited))
    return releases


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


def lint_static(root: Path, cache: dict[Path, str], jobs: int) -> list[str]:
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

    chart_dirs = sorted(p.parent for p in (root / "platform").rglob("Chart.yaml"))
    errors.extend(run_parallel(chart_dirs, lambda d: run_cmd(["helm", "lint", str(d)]) and None, lambda d: f"helm lint {d.relative_to(root)}", jobs))
    print(f"Linted local Helm charts ({len(chart_dirs)} charts)")

    if not kust_errors:
        local_hrs = [hr for hr in discover_flux_releases(root, cache) if hr.source_kind == "GitRepository"]

        def _check_local(hr: HelmReleaseSpec) -> None:
            chart_path = (REPO_ROOT / hr.chart.lstrip("./")).resolve()
            if not (chart_path / "Chart.yaml").is_file():
                raise FileNotFoundError(f"Local chart not found: {chart_path}")
            for doc in yaml.safe_load_all(render_helm_release(hr, chart_path)):
                if not isinstance(doc, dict):
                    continue
                if doc.get("kind") == "NetworkAttachmentDefinition":
                    json.loads((doc.get("spec") or {}).get("config", ""))
                elif doc.get("kind") in WORKLOAD_KINDS:
                    nets = ((((doc.get("spec") or {}).get("template") or {}).get("metadata") or {}).get("annotations") or {}).get("k8s.v1.cni.cncf.io/networks")
                    if nets is not None:
                        json.loads(nets)

        errors.extend(run_parallel(local_hrs, _check_local, lambda hr: f"local HelmRelease {hr.label}", jobs))
        print(f"Templated local HelmReleases + Multus JSON ({len(local_hrs)} releases)")

    return errors


def lint_helm(root: Path, cache: dict[Path, str], jobs: int) -> list[str]:
    """Pull unique remote/OCI charts once and render every Flux HelmRepository release."""
    errors: list[str] = []
    remote_hrs = [hr for hr in discover_flux_releases(root, cache) if hr.source_kind == "HelmRepository"]

    unique_charts: dict[tuple[str, str, str, str], RepoSpec] = {}
    for hr in remote_hrs:
        if hr.repo is None or not hr.version:
            errors.append(f"HelmRelease {hr.label}: missing repo or chart version")
        else:
            unique_charts[(hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)] = hr.repo
    if errors:
        return errors

    archives: dict[tuple[str, str, str, str], Path] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        def _pull(idx_item: tuple[int, tuple[tuple[str, str, str, str], RepoSpec]]) -> None:
            idx, (key, repo) = idx_item
            _, url, chart_name, version = key
            dest = tmp / f"chart-{idx}"
            dest.mkdir(parents=True, exist_ok=True)
            if repo.repo_type == "oci" or url.startswith("oci://"):
                run_cmd(["helm", "pull", f"{url.rstrip('/')}/{chart_name}", "--version", version, "--destination", str(dest)])
            else:
                run_cmd(["helm", "pull", chart_name, "--repo", url, "--version", version, "--destination", str(dest)])
            tgz = next(dest.glob("*.tgz"), None)
            if tgz is None:
                raise FileNotFoundError(f"No .tgz downloaded for {chart_name}@{version}")
            archives[key] = tgz

        pull_items = list(enumerate(unique_charts.items()))
        pull_errors = run_parallel(pull_items, _pull, lambda item: f"helm pull {item[1][0][2]}@{item[1][0][3]} ({item[1][0][1]})", min(jobs, 4))
        errors.extend(pull_errors)
        if pull_errors:
            return errors
        print(f"Pulled remote Helm charts ({len(archives)} unique charts)")

        def _template(hr: HelmReleaseSpec) -> None:
            assert hr.repo is not None and hr.version is not None
            out = render_helm_release(hr, archives[(hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)])
            if not any(d is not None for d in yaml.safe_load_all(out)):
                raise RuntimeError(f"No Kubernetes manifests rendered for {hr.label}")

        errors.extend(run_parallel(remote_hrs, _template, lambda hr: f"remote HelmRelease {hr.label}", jobs))
        print(f"Templated remote HelmReleases ({len(remote_hrs)} releases)")

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", choices=("static", "helm", "all"), default="all", help="Validation scope.")
    parser.add_argument("--jobs", type=int, default=8, help="Max worker threads for parallel checks.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run selected Kubernetes validation suite."""
    args = parse_args(argv)
    cache: dict[Path, str] = {}
    errors: list[str] = []
    if args.mode in ("static", "all"):
        errors.extend(lint_static(KUBERNETES_ROOT, cache, args.jobs))
    if args.mode in ("helm", "all"):
        errors.extend(lint_helm(KUBERNETES_ROOT, cache, args.jobs))
    if errors:
        print(f"\nFAILED ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
