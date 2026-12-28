resource "proxmox_virtual_environment_role" "opentofu" {
  role_id = "OpenTofu"
  privileges = [
    "Datastore.Allocate",
    "Datastore.AllocateSpace",
    "Datastore.AllocateTemplate",
    "Datastore.Audit",
    "Pool.Allocate",
    "Pool.Audit",
    "SDN.Use",
    "Sys.AccessNetwork",
    "Sys.Audit",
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

resource "proxmox_virtual_environment_role" "omni" {
  role_id = "OmniProvisioner"
  privileges = [
    "Datastore.Allocate",
    "Datastore.AllocateSpace",
    "Datastore.AllocateTemplate",
    "Datastore.Audit",
    "Pool.Allocate",
    "Pool.Audit",
    "SDN.Use",
    "Sys.AccessNetwork",
    "Sys.Audit",
    "VM.Allocate",
    "VM.Audit",
    "VM.Config.CDROM",
    "VM.Config.CPU",
    "VM.Config.Cloudinit",
    "VM.Config.Disk",
    "VM.Config.HWType",
    "VM.Config.Memory",
    "VM.Config.Network",
    "VM.Config.Options",
    "VM.PowerMgmt",
  ]
}

resource "proxmox_virtual_environment_user" "omni" {
  user_id = "omni@pve"
  enabled = true
  comment = "Sidero Omni Proxmox infra provider"
}

resource "proxmox_acl" "omni_user_root_audit" {
  path      = "/"
  user_id   = proxmox_virtual_environment_user.omni.user_id
  role_id   = proxmox_virtual_environment_role.omni_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "omni_proxmox_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!proxmox"
  role_id   = proxmox_virtual_environment_role.omni_cluster_audit.role_id
  propagate = false
}

resource "proxmox_virtual_environment_role" "omni_cluster_audit" {
  role_id    = "OmniClusterAudit"
  privileges = ["Sys.Audit"]
}

resource "proxmox_virtual_environment_role" "omni_vm_options" {
  role_id    = "OmniVMOptions"
  privileges = ["VM.Config.Options"]
}

resource "proxmox_acl" "omni_kube_platform_control_plane_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!kube-platform-control-plane"
  role_id   = proxmox_virtual_environment_role.omni_cluster_audit.role_id
  propagate = false
}

# PVE::API2::Qemu::create_vm validates tags via assert_tag_permissions with
# $pool = undef before assigning the VM to /pool/kubernetes, so Omni tokens need
# VM.Config.Options (only) on /vms.
resource "proxmox_acl" "omni_user_vms_options" {
  path      = "/vms"
  user_id   = proxmox_virtual_environment_user.omni.user_id
  role_id   = proxmox_virtual_environment_role.omni_vm_options.role_id
  propagate = true
}

resource "proxmox_acl" "omni_proxmox_vms_options" {
  path      = "/vms"
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!proxmox"
  role_id   = proxmox_virtual_environment_role.omni_vm_options.role_id
  propagate = true
}

resource "proxmox_acl" "omni_kube_platform_control_plane_vms_options" {
  path      = "/vms"
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!kube-platform-control-plane"
  role_id   = proxmox_virtual_environment_role.omni_vm_options.role_id
  propagate = true
}

locals {
  omni_user_acl_paths = toset([
    "/nodes/beelink-eq14-1",
    "/nodes/beelink-eq14-2",
    "/nodes/hp-prodesk-600-1",
    "/nodes/hp-prodesk-600-2",
    "/nodes/hp-prodesk-600-3",
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/storage/local",
    "/storage/${proxmox_storage_zfspool.zfs_kube_platform.id}",
    "/sdn",
  ])

  omni_proxmox_token_acl_paths = toset([
    "/nodes/hp-prodesk-600-1",
    "/nodes/hp-prodesk-600-2",
    "/nodes/hp-prodesk-600-3",
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/storage/local",
    "/storage/${proxmox_storage_zfspool.zfs_kube_platform.id}",
    "/sdn",
  ])

  omni_kube_platform_control_plane_acl_paths = toset([
    "/nodes/beelink-eq14-1",
    "/nodes/beelink-eq14-2",
    "/nodes/hp-prodesk-600-3",
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/storage/local",
    "/storage/${proxmox_storage_zfspool.zfs_kube_platform.id}",
    "/sdn",
  ])
}

resource "proxmox_acl" "omni_user" {
  for_each = local.omni_user_acl_paths

  path      = each.value
  user_id   = proxmox_virtual_environment_user.omni.user_id
  role_id   = proxmox_virtual_environment_role.omni.role_id
  propagate = true
}

resource "proxmox_acl" "omni_token" {
  for_each = local.omni_proxmox_token_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!proxmox"
  role_id   = proxmox_virtual_environment_role.omni.role_id
  propagate = true
}

resource "proxmox_acl" "omni_kube_platform_control_plane_token" {
  for_each = local.omni_kube_platform_control_plane_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.omni.user_id}!kube-platform-control-plane"
  role_id   = proxmox_virtual_environment_role.omni.role_id
  propagate = true
}

resource "proxmox_virtual_environment_user" "admin" {
  user_id = "admin@pve"
  enabled = true
  comment = "Proxmox cluster administrator"
}

resource "proxmox_acl" "admin_user" {
  path      = "/"
  user_id   = proxmox_virtual_environment_user.admin.user_id
  role_id   = "Administrator"
  propagate = true
}

resource "proxmox_virtual_environment_role" "proxmox_ccm" {
  role_id = "ProxmoxCCM"
  privileges = [
    "Sys.Audit",
    "VM.Audit",
  ]
}

resource "proxmox_virtual_environment_role" "proxmox_csi" {
  role_id = "ProxmoxCSI"
  privileges = [
    "Datastore.Allocate",
    "Datastore.AllocateSpace",
    "Datastore.Audit",
    "VM.Audit",
    "VM.Config.Disk",
  ]
}

resource "proxmox_virtual_environment_user" "kubernetes_ccm" {
  user_id = "kubernetes-ccm@pve"
  enabled = true
  comment = "Kubernetes Proxmox Cloud Controller Manager"
}

resource "proxmox_virtual_environment_role" "proxmox_ccm_cluster_audit" {
  role_id    = "ProxmoxCCMClusterAudit"
  privileges = ["Sys.Audit"]
}

# Proxmox requires non-propagating root Sys.Audit for /cluster/ha/groups metadata lookups.
resource "proxmox_acl" "kubernetes_ccm_user_root_audit" {
  path      = "/"
  user_id   = proxmox_virtual_environment_user.kubernetes_ccm.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_ccm_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_ccm_kube_platform_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_ccm_kube_internal_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_ccm_kube_dmz_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_ccm_kube_home_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm_cluster_audit.role_id
  propagate = false
}

resource "proxmox_virtual_environment_user" "kubernetes_csi" {
  user_id = "kubernetes-csi@pve"
  enabled = true
  comment = "Kubernetes Proxmox CSI Plugin"
}

locals {
  kubernetes_ccm_user_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_internal.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_dmz.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_home.pool_id}",
    "/nodes",
  ])

  kubernetes_ccm_kube_platform_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/nodes",
  ])

  kubernetes_csi_user_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_internal.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_dmz.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_home.pool_id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_platform.id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_internal.id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_dmz.id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_home.id}",
    "/storage/media-lvm",
    "/nodes",
  ])

  kubernetes_csi_kube_platform_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.kubernetes.pool_id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_platform.id}",
    "/nodes",
  ])
}

resource "proxmox_acl" "kubernetes_ccm_user" {
  for_each = local.kubernetes_ccm_user_acl_paths

  path      = each.value
  user_id   = proxmox_virtual_environment_user.kubernetes_ccm.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_token" {
  for_each = local.kubernetes_ccm_kube_platform_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_user" {
  for_each = local.kubernetes_csi_user_acl_paths

  path      = each.value
  user_id   = proxmox_virtual_environment_user.kubernetes_csi.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_token" {
  for_each = local.kubernetes_csi_kube_platform_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_internal_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_internal.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_internal_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_internal_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_internal.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_internal_zfs_storage_token" {
  path      = "/storage/${proxmox_storage_zfspool.zfs_kube_internal.id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_internal_media_storage_token" {
  path      = "/storage/media-lvm"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_internal_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-internal"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_dmz_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_dmz.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_dmz_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_dmz_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_dmz.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_dmz_zfs_storage_token" {
  path      = "/storage/${proxmox_storage_zfspool.zfs_kube_dmz.id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_dmz_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-dmz"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_home_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_home.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_ccm_kube_home_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_ccm.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_ccm.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_home_pool_token" {
  path      = "/pool/${proxmox_virtual_environment_pool.kube_home.pool_id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_home_zfs_storage_token" {
  path      = "/storage/${proxmox_storage_zfspool.zfs_kube_home.id}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_home_media_storage_token" {
  path      = "/storage/media-lvm"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_csi_kube_home_nodes_token" {
  path      = "/nodes"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_csi.user_id}!kube-home"
  role_id   = proxmox_virtual_environment_role.proxmox_csi.role_id
  propagate = true
}

resource "proxmox_virtual_environment_role" "proxmox_capi" {
  role_id = "ProxmoxCAPI"
  privileges = [
    "Datastore.Allocate",
    "Datastore.AllocateSpace",
    "Datastore.AllocateTemplate",
    "Datastore.Audit",
    "Pool.Allocate",
    "Pool.Audit",
    "SDN.Use",
    "Sys.Audit",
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
    "VM.PowerMgmt",
  ]
}

resource "proxmox_virtual_environment_role" "proxmox_capi_template_reader" {
  role_id = "ProxmoxCAPITemplateReader"
  privileges = [
    "Datastore.Audit",
    "Pool.Audit",
    "VM.Audit",
    "VM.Clone",
  ]
}

resource "proxmox_virtual_environment_user" "kubernetes_capi" {
  user_id = "kubernetes-capi@pve"
  enabled = true
  comment = "Cluster API Provider for Proxmox (CAPMOX)."
}

resource "proxmox_virtual_environment_role" "proxmox_capi_cluster_audit" {
  role_id    = "ProxmoxCAPIClusterAudit"
  privileges = ["Sys.Audit"]
}

# CAPMOX needs non-propagating root Sys.Audit for /cluster/status lookups during VM reconciliation and deletion.
resource "proxmox_acl" "kubernetes_capi_user_root_audit" {
  path      = "/"
  user_id   = proxmox_virtual_environment_user.kubernetes_capi.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_capi_cluster_audit.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_capi_kube_platform_root_audit" {
  path      = "/"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_capi.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_capi_cluster_audit.role_id
  propagate = false
}

locals {
  proxmox_capi_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.kube_internal.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_dmz.pool_id}",
    "/pool/${proxmox_virtual_environment_pool.kube_home.pool_id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_internal.id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_dmz.id}",
    "/storage/${proxmox_storage_zfspool.zfs_kube_home.id}",
    "/storage/local",
    "/sdn/zones/localnetwork/vmbr0",
    "/nodes",
  ])

  proxmox_capi_template_acl_paths = toset([
    "/pool/${proxmox_virtual_environment_pool.templates.pool_id}",
    "/storage/${proxmox_storage_zfspool.zfs_templates.id}",
  ])
}

resource "proxmox_acl" "kubernetes_capi_user" {
  for_each = local.proxmox_capi_acl_paths

  path      = each.value
  user_id   = proxmox_virtual_environment_user.kubernetes_capi.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_capi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_capi_token" {
  for_each = local.proxmox_capi_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.kubernetes_capi.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_capi.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_capi_template_user" {
  for_each = local.proxmox_capi_template_acl_paths

  path      = each.value
  user_id   = proxmox_virtual_environment_user.kubernetes_capi.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_capi_template_reader.role_id
  propagate = true
}

resource "proxmox_acl" "kubernetes_capi_template_token" {
  for_each = local.proxmox_capi_template_acl_paths

  path      = each.value
  token_id  = "${proxmox_virtual_environment_user.kubernetes_capi.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_capi_template_reader.role_id
  propagate = true
}

resource "proxmox_virtual_environment_role" "proxmox_pci_mapping_user" {
  role_id    = "ProxmoxPCIMappingUser"
  privileges = ["Mapping.Use"]
}

resource "proxmox_acl" "opentofu_igpu_mapping_user" {
  path      = "/mapping/pci/${proxmox_hardware_mapping_pci.igpu_hd630.name}"
  user_id   = proxmox_virtual_environment_user.opentofu.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_pci_mapping_user.role_id
  propagate = false
}

resource "proxmox_acl" "opentofu_igpu_mapping_token" {
  path      = "/mapping/pci/${proxmox_hardware_mapping_pci.igpu_hd630.name}"
  token_id  = "${proxmox_virtual_environment_user.opentofu.user_id}!provider"
  role_id   = proxmox_virtual_environment_role.proxmox_pci_mapping_user.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_capi_igpu_mapping_user" {
  path      = "/mapping/pci/${proxmox_hardware_mapping_pci.igpu_hd630.name}"
  user_id   = proxmox_virtual_environment_user.kubernetes_capi.user_id
  role_id   = proxmox_virtual_environment_role.proxmox_pci_mapping_user.role_id
  propagate = false
}

resource "proxmox_acl" "kubernetes_capi_igpu_mapping_token" {
  path      = "/mapping/pci/${proxmox_hardware_mapping_pci.igpu_hd630.name}"
  token_id  = "${proxmox_virtual_environment_user.kubernetes_capi.user_id}!kube-platform"
  role_id   = proxmox_virtual_environment_role.proxmox_pci_mapping_user.role_id
  propagate = false
}
