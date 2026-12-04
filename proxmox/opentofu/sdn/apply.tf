resource "proxmox_sdn_applier" "this" {
  on_create  = true
  on_destroy = true

  depends_on = [
    proxmox_sdn_zone_vxlan.vpczone,
    proxmox_sdn_vnet.vpctrunk,
  ]

  lifecycle {
    replace_triggered_by = [
      proxmox_sdn_zone_vxlan.vpczone,
      proxmox_sdn_vnet.vpctrunk,
    ]
  }
}
