resource "proxmox_sdn_vnet" "vpctrunk" {
  id         = "vpctrunk"
  zone       = proxmox_sdn_zone_vxlan.vpczone.id
  tag        = 10000
  vlan_aware = true
  alias      = "Tenant VPC VXLAN Trunk."
}
