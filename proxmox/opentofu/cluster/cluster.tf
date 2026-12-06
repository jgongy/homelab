resource "proxmox_cluster_options" "homelab" {
  keyboard = "en-us"
  next_id = {
    lower = 80000
    upper = 80999
  }
}
