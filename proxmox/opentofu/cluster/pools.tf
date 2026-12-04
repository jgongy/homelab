resource "proxmox_virtual_environment_pool" "kubernetes" {
  pool_id = "kubernetes"
  comment = "Kubernetes clusters managed by Sidero Omni."
}

resource "proxmox_virtual_environment_pool" "kube_internal" {
  pool_id = "kube-internal"
  comment = "Tenant kube-internal Kubernetes worker VMs."
}
