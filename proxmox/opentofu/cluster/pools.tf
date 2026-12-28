resource "proxmox_virtual_environment_pool" "kubernetes" {
  pool_id = "kubernetes"
  comment = "Kubernetes clusters managed by Sidero Omni."
}

resource "proxmox_virtual_environment_pool" "kube_internal" {
  pool_id = "kube-internal"
  comment = "Tenant kube-internal Kubernetes worker VMs."
}

resource "proxmox_virtual_environment_pool" "kube_home" {
  pool_id = "kube-home"
  comment = "Tenant kube-home Kubernetes worker VMs."
}

resource "proxmox_virtual_environment_pool" "kube_dmz" {
  pool_id = "kube-dmz"
  comment = "Tenant kube-dmz Kubernetes worker VMs."
}

resource "proxmox_virtual_environment_pool" "templates" {
  pool_id = "templates"
  comment = "Read-only VM templates shared with CAPMOX."
}
