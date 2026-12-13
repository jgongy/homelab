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
    raise SystemExit(
        f"PyYAML is required ({exc}). Run with: {venv_python} {__file__}"
    ) from exc

KUBERNETES_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = KUBERNETES_ROOT.parent
SCAN_ROOTS = ("platform", "tenants", "clusters")
FLUX_KS_API_PREFIX = "kustomize.toolkit.fluxcd.io/"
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
    proc = subprocess.run(
        args,
        cwd=cwd,
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        tail = "\n".join(detail.splitlines()[-20:]) if detail else f"exit code {proc.returncode}"
        raise RuntimeError(f"Command {' '.join(args)} failed:\n{tail}")
    return proc.stdout


def kustomize_build(directory: Path, cache: dict[Path, str]) -> str:
    """Render a Kustomize directory once and cache stdout."""
    resolved = directory.resolve()
    cached = cache.get(resolved)
    if cached is not None:
        return cached
    out = run_cmd(["kubectl", "kustomize", str(resolved)])
    cache[resolved] = out
    return out


def substitute_vars(text: str, subs: dict[str, str], enabled: bool) -> str:
    """Apply Flux postBuild simple ${var} and ${var:-default} substitutions."""
    if not enabled or not subs:
        return text

    def _replace(match: re.Match[str]) -> str:
        key, default = match.group(1), match.group(2)
        if key in subs:
            return subs[key]
        return default if default is not None else match.group(0)

    return VAR_PATTERN.sub(_replace, text)


def run_parallel[T](
    items: Iterable[T],
    fn: Callable[[T], None],
    label_fn: Callable[[T], str],
    max_workers: int,
) -> list[str]:
    """Execute checks concurrently and return formatted failure messages."""
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fn, item): label_fn(item) for item in items}
        for fut in as_completed(futures):
            label = futures[fut]
            try:
                fut.result()
            except Exception as exc:
                errors.append(f"{label}: {exc}")
    return sorted(errors)


def find_yaml_files(root: Path) -> list[Path]:
    """Return non-Helm-template YAML files under platform, tenants, and clusters."""
    files: list[Path] = []
    for sub in SCAN_ROOTS:
        base = root / sub
        if not base.exists():
            continue
        for ext in ("*.yaml", "*.yml"):
            for path in base.rglob(ext):
                if "templates" not in path.parts:
                    files.append(path)
    return sorted(set(files))


def find_json_files(root: Path) -> list[Path]:
    """Return JSON files under platform, tenants, clusters, and scripts."""
    files: list[Path] = []
    for sub in (*SCAN_ROOTS, "scripts"):
        base = root / sub
        if base.exists():
            files.extend(base.rglob("*.json"))
    return sorted(set(files))


def find_python_files(root: Path) -> list[Path]:
    """Return Python files under scripts, platform, tenants, and clusters."""
    files: list[Path] = []
    for sub in ("scripts", *SCAN_ROOTS):
        base = root / sub
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" not in path.parts:
                files.append(path)
    return sorted(set(files))


def find_kustomization_dirs(root: Path) -> list[Path]:
    """Return all directories containing kustomization.yaml."""
    dirs: list[Path] = []
    for sub in SCAN_ROOTS:
        base = root / sub
        if base.exists():
            dirs.extend(p.parent for p in base.rglob("kustomization.yaml"))
    return sorted(set(dirs))


def resolve_ks_dir(spec_path: str) -> Path:
    """Resolve a Flux Kustomization spec.path relative to kubernetes/ or repo root."""
    rel = spec_path.strip().lstrip("./")
    if rel.startswith("kubernetes/"):
        return (REPO_ROOT / rel).resolve()
    return (KUBERNETES_ROOT / rel).resolve()


def _record_helm_repository(doc: dict, repos: dict[tuple[str, str], RepoSpec]) -> None:
    """Register a HelmRepository manifest in the lookup map."""
    meta = doc.get("metadata", {})
    ns = str(meta.get("namespace") or "flux-system")
    spec = doc.get("spec", {})
    repos[(ns, str(meta["name"]))] = RepoSpec(
        repo_type=str(spec.get("type") or "http"),
        url=str(spec["url"]),
    )


def _resolve_helm_release(
    cluster: str,
    ks_name: str,
    hr_doc: dict,
    cms: dict[tuple[str, str], ConfigMapEntry],
    repos: dict[tuple[str, str], RepoSpec],
) -> HelmReleaseSpec:
    """Resolve chart source, repository URL, and substituted values for one HelmRelease."""
    meta = hr_doc.get("metadata", {})
    spec = hr_doc.get("spec", {})
    hr_name = str(meta["name"])
    hr_ns = str(meta.get("namespace") or "default")
    target_ns = str(spec.get("targetNamespace") or hr_ns)
    release_name = str(spec.get("releaseName") or hr_name)

    chart_spec = spec["chart"]["spec"]
    chart = str(chart_spec["chart"])
    version = str(chart_spec["version"]) if chart_spec.get("version") is not None else None
    src_ref = chart_spec["sourceRef"]
    src_kind = str(src_ref["kind"])
    src_name = str(src_ref["name"])
    src_ns = str(src_ref.get("namespace") or hr_ns)

    repo: RepoSpec | None = None
    if src_kind == "HelmRepository":
        repo = repos.get((src_ns, src_name))
        if repo is None:
            raise ValueError(
                f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing HelmRepository {src_ns}/{src_name}"
            )
    elif src_kind != "GitRepository":
        raise ValueError(
            f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported sourceRef kind {src_kind}"
        )

    values_yamls: list[str] = []
    for vf in spec.get("valuesFrom") or []:
        kind = vf.get("kind")
        if kind == "Secret":
            # Runtime Secrets (for example Tailscale credentials) live in OpenBao/ESO, not Git.
            continue
        if kind != "ConfigMap":
            raise ValueError(
                f"HelmRelease {cluster}/{ks_name}/{hr_name}: unsupported valuesFrom kind {kind}"
            )
        cm_name = str(vf["name"])
        cm_key = str(vf.get("valuesKey") or "values.yaml")
        cm_entry = cms.get((hr_ns, cm_name)) or cms.get((target_ns, cm_name))
        if cm_entry is None:
            raise ValueError(
                f"HelmRelease {cluster}/{ks_name}/{hr_name}: missing valuesFrom ConfigMap {cm_name}"
            )
        if cm_key not in cm_entry.data:
            raise ValueError(
                f"HelmRelease {cluster}/{ks_name}/{hr_name}: key {cm_key!r} missing in ConfigMap {cm_name}"
            )
        values_yamls.append(
            substitute_vars(cm_entry.data[cm_key], cm_entry.subs, cm_entry.substitute_enabled)
        )

    if spec.get("values"):
        values_yamls.append(yaml.safe_dump(spec["values"], sort_keys=False))

    return HelmReleaseSpec(
        cluster=cluster,
        kustomization=ks_name,
        name=hr_name,
        namespace=hr_ns,
        release_name=release_name,
        target_namespace=target_ns,
        source_kind=src_kind,
        chart=chart,
        version=version,
        repo=repo,
        values_yamls=tuple(values_yamls),
    )


def _scan_flux_root(
    cluster: str,
    root_dir: Path,
    inherited_repos: dict[tuple[str, str], RepoSpec],
    cache: dict[Path, str],
    visited_roots: set[Path],
) -> list[HelmReleaseSpec]:
    """Recursively collect HelmReleases and ConfigMaps from a Flux Kustomization tree."""
    resolved_root = root_dir.resolve()
    if resolved_root in visited_roots:
        return []
    visited_roots.add(resolved_root)

    repos = dict(inherited_repos)
    flux_kustomizations: list[dict] = []
    for doc in yaml.safe_load_all(kustomize_build(resolved_root, cache)):
        if not isinstance(doc, dict):
            continue
        api_version = str(doc.get("apiVersion", ""))
        kind = doc.get("kind")
        if kind == "HelmRepository":
            _record_helm_repository(doc, repos)
        elif kind == "Kustomization" and api_version.startswith(FLUX_KS_API_PREFIX):
            flux_kustomizations.append(doc)

    cms: dict[tuple[str, str], ConfigMapEntry] = {}
    pending_hrs: list[tuple[str, dict]] = []
    releases: list[HelmReleaseSpec] = []

    for ks in flux_kustomizations:
        ks_name = str(ks["metadata"]["name"])
        ks_dir = resolve_ks_dir(ks["spec"]["path"])
        subs = {
            str(k): str(v)
            for k, v in (ks.get("spec", {}).get("postBuild", {}).get("substitute") or {}).items()
        }
        docs = [d for d in yaml.safe_load_all(kustomize_build(ks_dir, cache)) if isinstance(d, dict)]

        has_nested_flux_ks = any(
            d.get("kind") == "Kustomization"
            and str(d.get("apiVersion", "")).startswith(FLUX_KS_API_PREFIX)
            for d in docs
        )
        if has_nested_flux_ks:
            releases.extend(
                _scan_flux_root(
                    cluster=f"{cluster}/{ks_name}",
                    root_dir=ks_dir,
                    inherited_repos=repos,
                    cache=cache,
                    visited_roots=visited_roots,
                )
            )
            continue

        for doc in docs:
            kind = doc.get("kind")
            meta = doc.get("metadata", {})
            ns = str(meta.get("namespace") or "default")
            if kind == "HelmRepository":
                _record_helm_repository(doc, repos)
            elif kind == "ConfigMap":
                ann = meta.get("annotations") or {}
                sub_enabled = ann.get("kustomize.toolkit.fluxcd.io/substitute") != "disabled"
                data = {str(k): str(v) for k, v in (doc.get("data") or {}).items()}
                cms[(ns, str(meta["name"]))] = ConfigMapEntry(
                    data=data,
                    subs=subs,
                    substitute_enabled=sub_enabled,
                )
            elif kind == "HelmRelease":
                pending_hrs.append((ks_name, doc))

    for ks_name, hr_doc in pending_hrs:
        releases.append(_resolve_helm_release(cluster, ks_name, hr_doc, cms, repos))

    return releases


def discover_flux_releases(root: Path, cache: dict[Path, str]) -> list[HelmReleaseSpec]:
    """Discover all Flux HelmReleases across top-level cluster overlays."""
    releases: list[HelmReleaseSpec] = []
    visited_roots: set[Path] = set()
    clusters_dir = root / "clusters"
    for entry in sorted(clusters_dir.iterdir()):
        if not entry.is_dir() or not (entry / "kustomization.yaml").exists():
            continue
        releases.extend(
            _scan_flux_root(
                cluster=entry.name,
                root_dir=entry,
                inherited_repos={},
                cache=cache,
                visited_roots=visited_roots,
            )
        )
    return releases


def render_helm_release(hr: HelmReleaseSpec, chart_ref: Path) -> str:
    """Run helm template against a local directory or downloaded .tgz with resolved values."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        cmd = [
            "helm",
            "template",
            hr.release_name,
            str(chart_ref),
            "--namespace",
            hr.target_namespace,
        ]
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

    yaml_files = find_yaml_files(root)
    for path in yaml_files:
        try:
            list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        except Exception as exc:
            errors.append(f"YAML {path.relative_to(root)}: {exc}")
    print(f"Verified YAML syntax ({len(yaml_files)} files)")

    json_files = find_json_files(root)
    for path in json_files:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"JSON {path.relative_to(root)}: {exc}")
    print(f"Verified JSON syntax ({len(json_files)} files)")

    py_files = find_python_files(root)
    for path in py_files:
        try:
            compile(path.read_text(encoding="utf-8"), str(path.relative_to(root)), "exec")
        except Exception as exc:
            errors.append(f"Python {path.relative_to(root)}: {exc}")
    print(f"Verified Python syntax ({len(py_files)} files)")

    kust_dirs = find_kustomization_dirs(root)

    def _check_kust(directory: Path) -> None:
        rendered = kustomize_build(directory, cache)
        list(yaml.safe_load_all(rendered))

    kust_errors = run_parallel(
        kust_dirs,
        _check_kust,
        lambda d: f"kustomize {d.relative_to(root)}",
        jobs,
    )
    errors.extend(kust_errors)
    print(f"Rendered Kustomize overlays ({len(kust_dirs)} directories)")

    chart_dirs = sorted(p.parent for p in (root / "platform").rglob("Chart.yaml"))
    chart_errors = run_parallel(
        chart_dirs,
        lambda d: run_cmd(["helm", "lint", str(d)]),
        lambda d: f"helm lint {d.relative_to(root)}",
        jobs,
    )
    errors.extend(chart_errors)
    print(f"Linted local Helm charts ({len(chart_dirs)} charts)")

    if not kust_errors:
        local_releases = [
            hr for hr in discover_flux_releases(root, cache) if hr.source_kind == "GitRepository"
        ]

        def _check_local_release(hr: HelmReleaseSpec) -> None:
            chart_path = (REPO_ROOT / hr.chart.lstrip("./")).resolve()
            if not (chart_path / "Chart.yaml").is_file():
                raise FileNotFoundError(f"Local chart not found: {chart_path}")
            rendered = render_helm_release(hr, chart_path)
            for doc in yaml.safe_load_all(rendered):
                if not isinstance(doc, dict):
                    continue
                kind = doc.get("kind")
                if kind == "NetworkAttachmentDefinition":
                    cfg = (doc.get("spec") or {}).get("config", "")
                    json.loads(cfg)
                elif kind in WORKLOAD_KINDS:
                    annotations = (
                        ((doc.get("spec") or {}).get("template") or {}).get("metadata") or {}
                    ).get("annotations") or {}
                    networks = annotations.get("k8s.v1.cni.cncf.io/networks")
                    if networks is not None:
                        json.loads(networks)

        local_errors = run_parallel(
            local_releases,
            _check_local_release,
            lambda hr: f"local HelmRelease {hr.label}",
            jobs,
        )
        errors.extend(local_errors)
        print(f"Templated local HelmReleases + Multus JSON ({len(local_releases)} releases)")

    return errors


def lint_helm(root: Path, cache: dict[Path, str], jobs: int) -> list[str]:
    """Pull unique remote/OCI charts once and render every Flux HelmRepository release."""
    errors: list[str] = []
    remote_releases = [
        hr for hr in discover_flux_releases(root, cache) if hr.source_kind == "HelmRepository"
    ]

    # Pull each unique (repo_type, url, chart, version) once into its own directory.
    unique_charts: dict[tuple[str, str, str, str], RepoSpec] = {}
    for hr in remote_releases:
        if hr.repo is None or not hr.version:
            errors.append(f"HelmRelease {hr.label}: missing repo or chart version")
            continue
        unique_charts[(hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)] = hr.repo

    if errors:
        return errors

    chart_archives: dict[tuple[str, str, str, str], Path] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        pull_items = list(unique_charts.items())

        def _pull_chart(idx_item: tuple[int, tuple[tuple[str, str, str, str], RepoSpec]]) -> None:
            idx, (key, repo) = idx_item
            _, url, chart_name, version = key
            dest = tmp / f"chart-{idx}"
            dest.mkdir(parents=True, exist_ok=True)
            if repo.repo_type == "oci" or url.startswith("oci://"):
                ref = f"{url.rstrip('/')}/{chart_name}"
                run_cmd(["helm", "pull", ref, "--version", version, "--destination", str(dest)])
            else:
                run_cmd(
                    [
                        "helm",
                        "pull",
                        chart_name,
                        "--repo",
                        url,
                        "--version",
                        version,
                        "--destination",
                        str(dest),
                    ]
                )
            tgz = next(dest.glob("*.tgz"), None)
            if tgz is None:
                raise FileNotFoundError(f"No .tgz downloaded for {chart_name}@{version}")
            chart_archives[key] = tgz

        pull_errors = run_parallel(
            list(enumerate(pull_items)),
            _pull_chart,
            lambda item: f"helm pull {item[1][0][2]}@{item[1][0][3]} ({item[1][0][1]})",
            min(jobs, 4),
        )
        errors.extend(pull_errors)
        if pull_errors:
            return errors
        print(f"Pulled remote Helm charts ({len(chart_archives)} unique charts)")

        def _template_remote(hr: HelmReleaseSpec) -> None:
            assert hr.repo is not None and hr.version is not None
            key = (hr.repo.repo_type, hr.repo.url, hr.chart, hr.version)
            rendered = render_helm_release(hr, chart_archives[key])
            # Verify Helm produced valid YAML manifests (not empty comments only).
            docs = [d for d in yaml.safe_load_all(rendered) if d is not None]
            if not docs:
                raise RuntimeError(f"No Kubernetes manifests rendered for {hr.label}")

        render_errors = run_parallel(
            remote_releases,
            _template_remote,
            lambda hr: f"remote HelmRelease {hr.label}",
            jobs,
        )
        errors.extend(render_errors)
        print(f"Templated remote HelmReleases ({len(remote_releases)} releases)")

    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        nargs="?",
        choices=("static", "helm", "all"),
        default="all",
        help="Validation scope: offline static checks, remote Helm templating, or both.",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=8,
        help="Maximum worker threads for parallel kustomize/helm checks.",
    )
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
