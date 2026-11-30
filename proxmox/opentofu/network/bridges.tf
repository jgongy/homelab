resource "proxmox_network_linux_bridge" "lan" {
  for_each = local.nodes

  node_name  = each.key
  name       = "vmbr0"
  ports      = [each.value.lan_port]
  vlan_aware = true
  vids       = "2-4094"
  autostart  = true
  comment    = each.value.lan_comment

  lifecycle {
    prevent_destroy = true
  }
}

resource "proxmox_network_linux_bridge" "wan" {
  for_each = local.wan_nodes

  node_name  = each.key
  name       = "vmbr1"
  ports      = [each.value.wan_port]
  vlan_aware = true
  vids       = "2-4094"
  autostart  = true
  comment    = each.value.wan_comment

  lifecycle {
    prevent_destroy = true
  }
}
