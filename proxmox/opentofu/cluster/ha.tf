resource "proxmox_haresource" "opnsense" {
  resource_id = "vm:125"
  state       = "started"
  failback    = true
  comment     = "OPNSense HA"
}

resource "proxmox_harule" "opnsense" {
  rule      = "ha-group-OPNSense"
  type      = "node-affinity"
  strict    = true
  resources = [proxmox_haresource.opnsense.resource_id]
  nodes = {
    "beelink-eq14-1" = null
    "beelink-eq14-2" = null
  }
  comment = "Routers Only"
}

resource "proxmox_harule" "any" {
  rule      = "ha-group-Any"
  type      = "node-affinity"
  strict    = false
  resources = ["vm:150"]
  nodes     = { for node in local.nodes : node => 1 }
  comment   = "Any"
}
