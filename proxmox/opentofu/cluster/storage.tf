resource "proxmox_storage_directory" "local" {
  id      = "local"
  path    = "/var/lib/vz"
  content = ["backup", "import", "iso", "snippets", "vztmpl"]
  shared  = false
}

resource "proxmox_storage_zfspool" "local_zfs" {
  id             = "local-zfs"
  zfs_pool       = "rpool"
  content        = ["images", "rootdir"]
  nodes          = local.nodes
  thin_provision = false
}

resource "proxmox_storage_lvmthin" "media_lvm" {
  id           = "media-lvm"
  volume_group = "media"
  thin_pool    = "data"
  content      = ["images"]
  nodes        = local.prodesk_nodes
}
