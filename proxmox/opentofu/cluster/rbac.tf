resource "proxmox_virtual_environment_role" "opentofu" {
  role_id = "OpenTofu"
  privileges = [
    "Datastore.Allocate",
    "Datastore.AllocateSpace",
    "Datastore.AllocateTemplate",
    "Datastore.Audit",
    "Pool.Allocate",
    "SDN.Use",
    "Sys.Audit",
    "Sys.Console",
    "VM.Allocate",
    "VM.Audit",
    "VM.Clone",
    "VM.Config.CDROM",
    "VM.Config.CPU",
    "VM.Config.Cloudinit",
    "VM.Config.Disk",
    "VM.Config.HWType",
    "VM.Config.Memory",
    "VM.Config.Network",
    "VM.Config.Options",
    "VM.GuestAgent.Audit",
    "VM.Migrate",
    "VM.PowerMgmt",
  ]
}

resource "proxmox_virtual_environment_role" "cert_sync" {
  role_id    = "CertSync"
  privileges = ["Sys.Modify"]
}

resource "proxmox_virtual_environment_group" "opentofu" {
  group_id = "opentofu"
}

resource "proxmox_virtual_environment_user" "opentofu" {
  user_id = "opentofu@pve"
  enabled = true
  groups  = [proxmox_virtual_environment_group.opentofu.group_id]
}

resource "proxmox_virtual_environment_user" "cert_sync" {
  user_id = "cert-sync@pve"
  enabled = true
  comment = "Automated TLS certificate sync"
}

resource "proxmox_acl" "opentofu_user" {
  path      = "/"
  user_id   = proxmox_virtual_environment_user.opentofu.user_id
  role_id   = proxmox_virtual_environment_role.opentofu.role_id
  propagate = true
}

resource "proxmox_acl" "opentofu_token" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.opentofu.user_id}!provider"
  role_id   = proxmox_virtual_environment_role.opentofu.role_id
  propagate = true
}

resource "proxmox_acl" "cert_sync_user" {
  path      = "/nodes"
  user_id   = proxmox_virtual_environment_user.cert_sync.user_id
  role_id   = proxmox_virtual_environment_role.cert_sync.role_id
  propagate = true
}

resource "proxmox_acl" "cert_sync_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.cert_sync.user_id}!tls"
  role_id   = proxmox_virtual_environment_role.cert_sync.role_id
  propagate = true
}
