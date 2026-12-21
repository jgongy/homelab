---
name: homelab-flux-ops
description: >-
  Use this skill when reconciling Flux GitRepositories, Kustomizations, or
  HelmReleases across kube-platform, kube-internal, kube-dmz, and kube-oci,
  or when inspecting Kamaji tenant cluster resources.
---

# Multi-Cluster Flux & Tenant Kubeconfig Operations

## Flux Topology
- **`kube-platform`:** Reconciles its own `flux-system/gitrepository/flux-system` and `flux-system/kustomization/*`.
- **`kube-internal`:** Manages all three tenant clusters via `gitrepository/flux-system`:
  - `flux-system/*` -> `kube-internal`
  - `flux-dmz/*` -> `kube-dmz` (via `kube-dmz-kubeconfig`)
  - `flux-oci/*` -> `kube-oci` (via `kube-oci-kubeconfig`)

## Non-Interactive Kubeconfig Access (No Browser Auth)
- Never trigger browser OIDC logins. Read platform kubeconfigs with `./omni/scripts/omnictl-openbao.py` (`chmod 0700` temp dir, `chmod 0600` files, `trap` cleanup):
  ```bash
  TMP=$(mktemp -d); chmod 0700 "$TMP"; trap 'rm -rf "$TMP"' EXIT
  ./omni/scripts/omnictl-openbao.py kubeconfig -c kube-platform -m=false --service-account --user=ops --ttl=30m "$TMP/platform.yaml" --force
  KUBECONFIG="$TMP/platform.yaml" kubectl -n tenant-internal get secret kube-internal-admin-kubeconfig -o jsonpath='{.data.admin\.conf}' | base64 -d > "$TMP/internal.yaml"
  ```
- For `kube-oci` from LAN, pass `--server="https://[fd0d:5283:9200:ca01::12]:6443"` if the Tailscale VIP (`fd7a:...`) times out.

## Safe Reconciliation Order
1. Annotate `gitrepository/flux-system` in `flux-system` and wait until `.status.artifact.revision` contains the target 12-char commit SHA.
2. Only **after** the `GitRepository` reflects the new SHA, annotate downstream `Kustomization`s (and then `HelmRelease`s if values changed), checking both `Ready=True` and `lastAppliedRevision`.
3. VictoriaMetrics `vmsingle` stores live in `kube-platform` (`vmsingle-vm-a:8429`) and `kube-internal` (`vmsingle-{vm,dmz,oci}-a:8429`) in namespace `monitoring`.
