resource "proxmox_virtual_environment_dns" "nodes" {
  for_each = local.nodes

  node_name = each.key
  domain    = "internal"
  servers   = ["fd0d:5283:9200:53::53", "10.16.0.53", "10.0.0.5"]
}

resource "proxmox_virtual_environment_time" "nodes" {
  for_each = local.nodes

  node_name = each.key
  time_zone = "America/New_York"
}
