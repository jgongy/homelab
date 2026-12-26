---
name: homelab-flux-ops
description: >-
  Use this skill when reconciling Flux GitRepositories, Kustomizations, or
  HelmReleases across kube-platform, kube-internal, kube-dmz, and kube-oci,
  or when inspecting Kamaji tenant cluster resources.
---

# Multi-Cluster Flux & Tenant Kubeconfig Operations

## Flux Topology & Layout
- **Manifest layout:** Uniform `kubernetes/components/<component>/{base,clusters/kube-<cluster>}/`, local Helm charts in `kubernetes/charts/<chart>/`, and tenant manifests in `kubernetes/tenants/<tenant>/`.
- **Content-addressed `ExternalArtifact`s:** `source-watcher` (`ArtifactGenerator` `spec.pathPattern`) under `kubernetes/clusters/kube-{platform,internal}/flux-artifacts/` dynamically slices `gitrepository/flux-system` into per-component (`kube-<cluster>-<component>`), per-tenant (`tenant-<tenant>`), local-chart (`chart-<chart>`), and cluster-def (`{dmz,oci}-cluster-defs`) `ExternalArtifact`s with pure content-hash digests (`latest@sha256:...`). Untouched slices keep identical digests and trigger zero downstream reconciliations.
- **`kube-platform`:** Reconciles its own `flux-system/gitrepository/flux-system`, `ArtifactGenerator`s, and `flux-system/kustomization/*` (via `ExternalArtifact`s).
- **`kube-internal`:** Manages all three tenant clusters via `gitrepository/flux-system` -> `ArtifactGenerator`s (`internal-components`, `dmz-components`, `oci-components`, `local-charts`, `cluster-defs`):
  - `flux-system/*` -> `kube-internal`
  - `flux-dmz/*` -> `kube-dmz` (via `kube-dmz-kubeconfig`, consuming `ExternalArtifact`s in `flux-system`)
  - `flux-oci/*` -> `kube-oci` (via `kube-oci-kubeconfig`, consuming `ExternalArtifact`s in `flux-system`)

## Non-Interactive Kubeconfig Access (No Browser Auth)
- Never trigger browser OIDC logins. Read platform kubeconfigs with `./omni/scripts/omnictl-openbao.py` (`chmod 0700` temp dir, `chmod 0600` files, `trap` cleanup):
  ```bash
  TMP=$(mktemp -d); chmod 0700 "$TMP"; trap 'rm -rf "$TMP"' EXIT
  ./omni/scripts/omnictl-openbao.py kubeconfig -c kube-platform -m=false --service-account --user=ops --ttl=30m "$TMP/platform.yaml" --force
  KUBECONFIG="$TMP/platform.yaml" kubectl -n tenant-internal get secret kube-internal-admin-kubeconfig -o jsonpath='{.data.admin\.conf}' | base64 -d > "$TMP/internal.yaml"
  ```
- For `kube-oci` from LAN, pass `--server="https://[fd0d:5283:9200:ca01::12]:6443"` if the Tailscale VIP (`fd7a:...`) times out.

## Safe Reconciliation Order
1. Wait on `gitrepository/flux-system` (`k8s_wait`, `expected_revision=<12-char-sha>`) until `.status.artifact.revision` contains the target SHA.
2. Only **after** the `GitRepository` reflects the new SHA, wait on `ArtifactGenerator`s (`api_version="source.extensions.fluxcd.io/v1beta1"`) and modified `ExternalArtifact`s (`api_version="source.toolkit.fluxcd.io/v1"`; revisions are `latest@sha256:...` content hashes, so only changed slices update), then wait on affected downstream `Kustomization`s/`HelmRelease`s.
3. VictoriaMetrics `vmsingle` stores live in `kube-platform` (`vmsingle-vm-a:8429`) and `kube-internal` (`vmsingle-{vm,dmz,oci}-a:8429`) in namespace `monitoring`.
