resource "proxmox_backup_job" "opnsense_beelink_eq14_1" {
  id             = "backup-b67dee1d-4bce"
  node           = "beelink-eq14-1"
  vmid           = ["125"]
  schedule       = "*/12:00"
  storage        = proxmox_storage_directory.local_backups.id
  mode           = "snapshot"
  compress       = "zstd"
  notes_template = "{{guestname}}"
  prune_backups  = { "keep-last" = "6" }
  fleecing       = { enabled = false }
  enabled        = true
  comment        = "Backup OPNSense"
}

resource "proxmox_backup_job" "opnsense_beelink_eq14_2" {
  id             = "backup-a4035417-081b"
  node           = "beelink-eq14-2"
  vmid           = ["125"]
  schedule       = "*/12:00"
  storage        = proxmox_storage_directory.local_backups.id
  mode           = "snapshot"
  compress       = "zstd"
  notes_template = "{{guestname}}"
  prune_backups  = { "keep-last" = "6" }
  fleecing       = { enabled = false }
  enabled        = true
  comment        = "Backup OPNSense"
}
