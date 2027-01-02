---
name: homelab-tetragon-ops
description: >-
  Use this skill before editing Tetragon TracingPolicies, DaemonSet Helm values,
  or debugging Tetragon alerts and Talos workloadIsolation behavior across
  the homelab clusters.
---

# Tetragon & Talos Runtime Security Guardrails

## Critical Talos Invariants
- **Keep `podSelector: matchLabels: {}` on host-secret policies:** Even with Talos `workloadIsolation: false`, Talos system services (`Containerd(etcd)`, `Containerd(kubelet)`) run in non-root PID namespaces (`Pid NotIn host_ns`). Omitting `podSelector` on `enforce-host-secret-reads` or `observe-sensitive-file-reads` causes BPF `lsmhooks: file_open` to kill `etcd` (`exit code 137`) on `/system/secrets/etcd/peer.crt`. Routing via `podSelector: matchLabels: {}` restricts matching to Kubernetes pod cgroups (`policyfilter`).
- **Single `matchArgs` per index:** Tetragon permits only one `matchArgs` filter predicate for a given argument `index` (e.g. projected ServiceAccount volume symlinks match via a single `Prefix` rule on `/var/run/secrets/kubernetes.io/serviceaccount/` and `/run/secrets/kubernetes.io/serviceaccount/`).
- **`matchBinaries` resolves shebangs and symlinks (`read_exe()`):** On Talos 6.x (`__LARGE_BPF_PROG`), Tetragon BPF `matchBinaries` compares `current->mm->exe_file` rather than the `bprm->filename` script path shown in userspace JSON (`process.binary`). For Alpine `#!/usr/bin/env bash` scripts (e.g., Forgejo git hooks), `matchBinaries` sees `/bin/busybox`; scope those exemptions with `matchCmdArgs` (0-based after `argv[0]`).
- **Selector and string-map limits with ordered `NoPost` short-circuiting:** Each hook allows up to 5 selectors and 5 `matchCmdArgs` filters per selector over the first 256 bytes of `argv`, evaluated top-to-bottom until the first match. Under `kprobe.multi` (default on Linux 6.x), outer string-filter BPF maps are capped at 8 entries per bucket across all kprobes in a `TracingPolicy` unless `spec.options: [{ name: disable-kprobe-multi, value: "true" }]` is set: at most 8 `Equal`/`NotEqual` filters up to 24 bytes in `string_maps_0`, 8 `Prefix`/`NotPrefix` filters including `matchBinaries`, and 8 `Postfix`/`NotPostfix` filters. Place negative `Post` guards before `NoPost` allowlists, followed by a fallback `Post` selector.

## Values & Verification
- `kubernetes/components/tetragon/base/release/values.yaml` is shared by `kube-home` and `kube-oci`, while `components/tetragon/clusters/kube-platform/release/values.yaml` merges only its `tetragonOperator.nodeSelector` override.
- Verify all Tetragon pods (`namespace: tetragon`, `app.kubernetes.io/name=tetragon`) report `0` non-enabled policies after any change: `12` enabled on `kube-platform` (9 base + 3 namespaced), `9` on `kube-home`, and `9` on `kube-oci`.
