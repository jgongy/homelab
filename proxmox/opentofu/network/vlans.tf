resource "proxmox_network_linux_vlan" "management" {
  for_each = local.nodes

  node_name = each.key
  name      = "vmbr0.99"
  address   = each.value.mgmt_cidr
  gateway   = "10.0.0.1"
  autostart = true
  comment   = "Management VLAN"

  lifecycle {
    prevent_destroy = true
  }
}
