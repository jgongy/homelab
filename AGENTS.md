# Homelab Repository Guidelines

## Read-Only Inspection First
- Prefer the `homelab-ro` MCP tools (`k8s_get`, `k8s_logs`, `k8s_events`, `k8s_pod_diagnose`, `k8s_top`, `k8s_wait`, `argo_build_wait`, `flux_status`, `vm_query`, `vlogs_query`, `alertmanager_alerts`) for read-only inspection across `platform`, `internal`, `dmz`, and `oci` before running `kubectl` via `run_command`. Use `cluster="all"`, `only_unhealthy=True`, `collapse_dependencies=True`, and `vlogs_query` `fields` / `mode="stats"` to keep outputs compact.
- For waiting on Jobs, Pods, workload rollouts, or Flux reconciliations across all 4 clusters, prefer `k8s_wait` with a `60s` default and `900s` max timeout, `fail_fast=True`, and SSE progress updates rather than shell polling loops with `homelabctl kube`. For Forgejo-triggered Argo BuildKit builds in `argo-builds`, prefer `argo_build_wait` with `artifact`, `tag`, `ref`, or `revision`: it defaults to `300s` up to `900s`, skips `noop` workflows, streams BuildKit step progress over SSE, and returns the pushed image digest on success or failure logs on error instead of raw timers or manual polling.
- `homelab-ro` enforces `agent-readonly-*` RBAC (`readonly-admin*` groups) with 15-minute Authentik OAuth access tokens and 24-hour refresh tokens (`https://authentik.platform.kube.internal.jackie.gg`; inspect/revoke centrally via Authentik Admin UI or `task kube:mcp:sessions` / `task kube:mcp:revoke`): `secrets`, `pods/exec`, `pods/attach`, `pods/portforward`, and mutations are denied.
- If a session lacks `homelab-ro` or requires Incus/Operations Center/Omni reads (`incus`, `operations-center`, `homelabctl omnictl`), use non-interactive CLI tools rather than inline browser auth.

## Version Control (`jj`) & Multi-Agent Isolation
- Always check `jj --no-pager status` before editing. Multiple agents may work concurrently in `/Users/jackie/github/homelab`.
- If `@` contains unrelated uncommitted changes, do **not** edit the primary working copy: create an isolated workspace (`jj workspace add "$TMP/ws" --name <topic> -r main`), perform edits/lints/pushes there, and remove it with `jj workspace forget <topic>`.
- End every commit description with a trailing period `.`.

## Validation & Secrets Hygiene
- Run `(cd kubernetes && task lint)` before pushing Kubernetes/Flux/Helm changes, and `task lint:tofu` for OpenTofu edits.
- Never print decoded OpenBao secrets, SOPS plaintexts, kubeconfigs, private keys, or Kubernetes `Secret` values to stdout or logs. Use `chmod 0700` temp directories (`chmod 0600` files) with cleanup traps when temporary kubeconfigs are needed.
- Write plain `TODO:` comments without parenthetical tags (e.g. `# TODO: ...`, not `# TODO(tag): ...`).

## Cluster & Infrastructure Invariants
- **No interactive Omni browser auth or `talosctl` via SideroV1:** Non-interactive access uses `homelabctl omnictl` (`kubeconfig --service-account`, `get machines`, `machine-logs`), `homelabctl kube --cluster <kube-platform|kube-internal|kube-dmz|kube-oci> -- ...`, and Incus / Operations Center CLIs (`incus`, `operations-center`) when host/VM intervention is needed.
- **Tenant API access:** `kube-internal`, `kube-dmz`, and `kube-oci` control planes are Kamaji pods on `kube-platform` (`tenant-{internal,dmz,oci}`). From LAN, `kube-oci` is reachable at `https://[fd0d:5283:9200:ca01::12]:6443` if its Tailscale VIP times out.
- **Observability:** Tetragon DaemonSets run in namespace `tetragon` (`app.kubernetes.io/name=tetragon`). VictoriaMetrics stores live in `kube-platform` (`vmsingle-vm-a`) and `kube-internal` (`vmsingle-{vm,dmz,oci}-a`, port `8429`).
- **Node scheduling:** Platform management workloads on `kube-platform` pin `nodeSelector: { role.homelab/pool: platform }`.

## Domain Runbooks (`.agents/skills/`)
- `homelab-jj-workflow` — safe isolated `jj workspace` commit/push workflow.
- `homelab-flux-ops` — cross-cluster Flux reconciliation order (`kube-platform` vs `kube-internal` managing `flux-dmz` and `flux-oci`).
- `homelab-tetragon-ops` — Talos `Containerd(etcd)` `podSelector` constraint and safe TracingPolicy verification.
