resource "proxmox_virtual_environment_dns" "nodes" {
  for_each = local.nodes

  node_name = each.key
  domain    = "internal"
  servers   = ["10.0.0.5", "10.0.0.6"]
}

resource "proxmox_virtual_environment_time" "nodes" {
  for_each = local.nodes

  node_name = each.key
  time_zone = "America/New_York"
}
