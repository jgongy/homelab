# Homelab Repository Guidelines

## Read-Only Inspection First
- Prefer `homelab-ro` MCP tools (`k8s_get`, `k8s_crd_schema`, `k8s_logs`, `k8s_events`, `k8s_pod_diagnose`, `k8s_top`, `k8s_wait`, `argo_build_wait`, `flux_status`, `vm_query`, `vlogs_query`, `alertmanager_alerts`) across `platform`, `home`, and `oci` over shelling out to `kubectl` or polling loops. Keep outputs compact (`only_unhealthy=True`, `collapse_dependencies=True`, `k8s_get` `fields`, `vlogs_query` `fields`/`mode="stats"`).
- `k8s_logs` supports workload prefixes (`deploy/`, `sts/`, `ds/`, `job/`), `label_selector`, `all_containers`, multi-container auto-selection, and `grep_regex`/`ignore_case`. `k8s_wait` and `argo_build_wait` use Kubernetes Watch with a `165s` checkpoint ceiling and pre-expiry token checkpointing (`reason="access_token_expiring"`).
- `homelab-ro` enforces `agent-readonly-*` RBAC (denies `secrets`, `pods/{exec,attach,portforward}`, `generators.external-secrets.io`, and mutations) with `60m` Authentik access tokens re-validated live against `/userinfo` every `10s`; inspect or revoke sessions within <=10s via `task kube:mcp:sessions` / `task kube:mcp:revoke`.
- When `homelab-ro` is unavailable or host/hypervisor inspection is needed, use non-interactive CLIs (`incus`, `operations-center`, `homelabctl omnictl`, `homelabctl kube`) rather than browser auth.

## Version Control (`jj`) & Multi-Agent Isolation
- Multiple agents work concurrently in `/Users/jackie/github/homelab`: always check `jj --no-pager status` before editing and use an isolated `jj workspace` per the `homelab-jj-workflow` skill whenever `@` has unrelated work or is behind `main`.
- End every commit description with a trailing period `.`.

## Validation & Secrets Hygiene
- Run `(cd kubernetes && task lint)` before pushing Kubernetes/Flux/Helm changes, and `task lint:tofu` for OpenTofu edits.
- Never print decoded OpenBao secrets, SOPS plaintexts, kubeconfigs, private keys, or Kubernetes `Secret` values. Use `chmod 0700` temp directories (`chmod 0600` files) with cleanup traps when temporary kubeconfigs are needed.
- Write plain `TODO:` comments without parenthetical tags (e.g. `# TODO: ...`, not `# TODO(tag): ...`).

## Cluster & Infrastructure Invariants
- **No interactive Omni browser auth or `talosctl` via SideroV1:** Use `homelabctl omnictl`, `homelabctl kube --cluster <kube-platform|kube-home|kube-oci> -- ...`, `incus`, or `operations-center`.
- **Tenant API access:** `kube-home` (`cluster-kube-home`) and `kube-oci` (`tenant-oci`) control planes run as Kamaji pods on `kube-platform`. From LAN, `kube-oci` is reachable at `https://[fd0d:5283:9200:ca01::12]:6443` via `--lan` if its Tailscale VIP times out.
- **Observability:** Tetragon DaemonSets run in namespace `tetragon` (`app.kubernetes.io/name=tetragon`). `kube-platform` VictoriaMetrics runs in namespace `monitoring` (`vmsingle-vm-a`, port `8428`).
- **Node scheduling:** Platform management workloads on `kube-platform` pin `nodeSelector: { role.homelab/pool: platform }`.

## Domain Runbooks (`.agents/skills/`)
- `homelab-jj-workflow` — safe isolated `jj workspace` commit/push workflow.
- `homelab-flux-ops` — Flux reconciliation order across `kube-platform`, `kube-home`, and `kube-oci`.
- `homelab-tetragon-ops` — Talos `Containerd(etcd)` `podSelector` constraint and safe TracingPolicy verification.
