resource "proxmox_storage_directory" "local" {
  id      = "local"
  path    = "/var/lib/vz"
  content = ["import", "iso", "snippets", "vztmpl"]
  shared  = false
}

resource "proxmox_storage_directory" "local_backups" {
  id      = "local-backups"
  path    = "/var/lib/vz/backups"
  content = ["backup"]
  shared  = false
}

resource "proxmox_storage_zfspool" "local_zfs" {
  id             = "local-zfs"
  zfs_pool       = "rpool"
  content        = ["images", "rootdir"]
  nodes          = local.nodes
  thin_provision = false
}

resource "proxmox_storage_zfspool" "zfs_kube_platform" {
  id       = "zfs-kube-platform"
  zfs_pool = "rpool/data/kube-platform"
  content  = ["images"]
  nodes = toset([
    "beelink-eq14-1",
    "beelink-eq14-2",
    "hp-prodesk-600-1",
    "hp-prodesk-600-2",
    "hp-prodesk-600-3",
  ])
  thin_provision = false
}

resource "proxmox_storage_zfspool" "zfs_kube_internal" {
  id             = "zfs-kube-internal"
  zfs_pool       = "rpool/data/kube-internal"
  content        = ["images"]
  nodes          = local.prodesk_nodes
  thin_provision = false
}

resource "proxmox_storage_zfspool" "zfs_kube_home" {
  id             = "zfs-kube-home"
  zfs_pool       = "rpool/data/kube-home"
  content        = ["images"]
  nodes          = local.prodesk_nodes
  thin_provision = false
}

resource "proxmox_storage_zfspool" "zfs_kube_dmz" {
  id             = "zfs-kube-dmz"
  zfs_pool       = "rpool/data/kube-dmz"
  content        = ["images"]
  nodes          = local.prodesk_nodes
  thin_provision = false
}

resource "proxmox_storage_zfspool" "zfs_templates" {
  id             = "zfs-templates"
  zfs_pool       = "rpool/data/templates"
  content        = ["images"]
  nodes          = local.prodesk_nodes
  thin_provision = false
}

resource "proxmox_storage_lvmthin" "media_lvm" {
  id           = "media-lvm"
  volume_group = "media"
  thin_pool    = "data"
  content      = ["images"]
  nodes        = local.prodesk_nodes
}
