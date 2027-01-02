---
name: homelab-flux-ops
description: >-
  Use this skill when reconciling Flux GitRepositories, Kustomizations, or
  HelmReleases across kube-platform, kube-home, and kube-oci, or when
  inspecting Kamaji tenant cluster resources.
---

# Multi-Cluster Flux & Tenant Kubeconfig Operations

## Flux Topology & Layout
- **Manifest layout:** `kubernetes/components/<component>/{base,clusters/kube-<cluster>}/`, local Helm charts in `kubernetes/charts/<chart>/`, and tenant manifests in `kubernetes/tenants/<tenant>/`.
- **Content-addressed `ExternalArtifact`s:** `source-watcher` (`ArtifactGenerator` `spec.pathPattern`) under `kubernetes/clusters/kube-{platform,home,oci}/flux-artifacts/` dynamically slices `gitrepository/flux-system` into per-component, per-tenant, and local-chart `ExternalArtifact`s with pure content-hash digests (`latest@sha256:...`). Untouched slices keep identical digests and trigger zero downstream reconciliations.
- **Autonomous cluster controllers:**
  - `kube-platform`: reconciles `kubernetes/clusters/kube-platform/` (`platform-components`, `platform-hosted-clusters`, `platform-tenant-secrets`, `platform-tenants`, `local-charts`).
  - `kube-home`: runs its own `FluxInstance` reconciling `kubernetes/clusters/kube-home/` (`base-components`, `home-components`, `local-charts`).
  - `kube-oci`: manifests live under `kubernetes/clusters/kube-oci/` (`flux-oci` namespace, `kube-oci-kubeconfig`).

## Non-Interactive Kubeconfig Access (No Browser Auth)
- Never trigger browser OIDC logins. Run `kubectl` against any cluster using `homelabctl kube` (creates a `0700`/`0600` ephemeral kubeconfig and cleans it up on exit):
  ```bash
  homelabctl kube --cluster kube-platform -- kubectl get nodes
  homelabctl kube --cluster kube-home -- kubectl get nodes
  homelabctl kube --cluster kube-oci --lan -- kubectl get nodes
  ```
- For direct `omnictl` operations, use `homelabctl omnictl ...`. For `kube-oci` from LAN, `--lan` rewrites the API endpoint to `https://[fd0d:5283:9200:ca01::12]:6443` when the Tailscale VIP (`fd7a:...`) times out.

## Safe Reconciliation Order
1. Wait on `gitrepository/flux-system` (`k8s_wait`, `expected_revision=<12-char-sha>`) until `.status.artifact.revision` contains the target SHA.
2. Only **after** the `GitRepository` reflects the new SHA, wait on `ArtifactGenerator`s (`api_version="source.extensions.fluxcd.io/v1beta1"`) and modified `ExternalArtifact`s (`api_version="source.toolkit.fluxcd.io/v1"`), then wait on affected downstream `Kustomization`s/`HelmRelease`s.
