resource "proxmox_virtual_environment_pool" "kubernetes" {
  pool_id = "kubernetes"
  comment = "Kubernetes clusters managed by Sidero Omni."
}
