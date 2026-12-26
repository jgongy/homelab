---
name: homelab-tetragon-ops
description: >-
  Use this skill before editing Tetragon TracingPolicies, DaemonSet Helm values,
  or debugging Tetragon alerts and Talos workloadIsolation behavior across
  the four homelab clusters.
---

# Tetragon & Talos Runtime Security Guardrails

## Critical Talos Invariants
- **Keep `podSelector: matchLabels: {}` on host-secret policies:** Even with Talos `workloadIsolation: false`, Talos system services (`Containerd(etcd)`, `Containerd(kubelet)`) run in non-root PID namespaces (`Pid NotIn host_ns`). Omitting `podSelector` on `enforce-host-secret-reads` or `observe-sensitive-file-reads` causes BPF `lsmhooks: file_open` to kill `etcd` (`exit code 137`) on `/system/secrets/etcd/peer.crt`. Routing via `podSelector: matchLabels: {}` restricts matching to Kubernetes pod cgroups (`policyfilter`).
- **Tetragon pod location:** DaemonSet pods run in namespace `tetragon` (`app.kubernetes.io/name=tetragon`), **not** `kube-system`.
- **Single `matchArgs` per index:** Tetragon permits only one `matchArgs` filter predicate for a given argument `index` (e.g. projected ServiceAccount volume symlinks match via a single `Prefix` rule on `/var/run/secrets/kubernetes.io/serviceaccount/` and `/run/secrets/kubernetes.io/serviceaccount/`).
- **`matchBinaries` resolves shebangs and symlinks (`read_exe()`):** On Talos 6.x (`__LARGE_BPF_PROG`), Tetragon BPF `matchBinaries` compares `current->mm->exe_file` rather than the `bprm->filename` script path shown in userspace JSON (`process.binary`). For Alpine `#!/usr/bin/env bash` scripts (e.g., Forgejo git hooks), `matchBinaries` sees `/bin/busybox`; scope those exemptions with `matchCmdArgs` (0-based after `argv[0]`).

## Values Synchronization
- Keep `kubernetes/components/tetragon/base/release/values.yaml`, `kubernetes/components/tetragon/clusters/kube-dmz/release/values.yaml`, and `kubernetes/components/tetragon/clusters/kube-oci/release/values.yaml` in sync (`components/tetragon/clusters/kube-platform/release/values.yaml` merges only its `tetragonOperator.nodeSelector` override).
- Verify all `18` Tetragon pods report `0` non-enabled policies after any change: `10` enabled on `kube-platform` (`10` pods: `9` cluster-wide + `1` namespaced `forgejo/observe-unexpected-shells-forgejo`) and `9` enabled on `kube-internal` (`3` pods), `kube-dmz` (`3` pods), and `kube-oci` (`2` pods).
