resource "proxmox_network_linux_vlan" "management" {
  for_each = local.nodes

  node_name = each.key
  name      = "vmbr0.99"
  address   = each.value.mgmt_cidr
  gateway   = "10.0.0.1"
  address6  = each.value.mgmt_cidr6
  gateway6  = "fd0d:5283:9200:1000::1"
  autostart = true
  comment   = "Management VLAN"

  lifecycle {
    prevent_destroy = true
  }
}
