locals {
  bridge_ports = {
    ether1 = {
      comment           = "Management"
      frame_types       = "admit-only-vlan-tagged"
      ingress_filtering = true
      pvid              = 1
      hw                = true
    }
    ether2 = {
      comment           = "Primary"
      frame_types       = "admit-only-untagged-and-priority-tagged"
      ingress_filtering = true
      pvid              = 2
      hw                = true
    }
    ether3 = {
      comment           = "IoT"
      frame_types       = "admit-only-untagged-and-priority-tagged"
      ingress_filtering = true
      pvid              = 4
      hw                = true
    }
    ether4 = {
      comment           = "Guest"
      frame_types       = "admit-only-untagged-and-priority-tagged"
      ingress_filtering = true
      pvid              = 99
      hw                = true
    }
    ether5 = {
      comment           = "Access Point"
      frame_types       = "admit-all"
      ingress_filtering = true
      pvid              = 99
      hw                = true
    }
  }

  bridge_vlans = {
    primary = {
      comment  = "Primary"
      vlan_ids = ["2"]
      tagged   = ["ether1", "bridge", "ether5"]
      untagged = ["ether2"]
    }
    iot = {
      comment  = "IoT"
      vlan_ids = ["4"]
      tagged   = ["ether1", "bridge", "ether5"]
      untagged = ["ether3"]
    }
    guest = {
      comment  = "Guest"
      vlan_ids = ["8"]
      tagged   = ["ether1", "bridge", "ether5"]
      untagged = []
    }
    management = {
      comment  = "Management"
      vlan_ids = ["99"]
      tagged   = ["ether1"]
      untagged = ["bridge", "ether4", "ether5"]
    }
  }
}

resource "routeros_interface_bridge" "bridge" {
  name              = "bridge"
  admin_mac         = "F4:1E:57:7A:4D:52"
  auto_mac          = false
  comment           = "defconf"
  pvid              = 99
  vlan_filtering    = true
  ingress_filtering = true
  protocol_mode     = "rstp"
}

resource "routeros_interface_bridge_port" "ports" {
  for_each = local.bridge_ports

  bridge            = routeros_interface_bridge.bridge.name
  interface         = each.key
  comment           = each.value.comment
  frame_types       = each.value.frame_types
  ingress_filtering = each.value.ingress_filtering
  pvid              = each.value.pvid
  hw                = each.value.hw
}

resource "routeros_interface_bridge_vlan" "vlans" {
  for_each = local.bridge_vlans

  bridge   = routeros_interface_bridge.bridge.name
  comment  = each.value.comment
  vlan_ids = each.value.vlan_ids
  tagged   = each.value.tagged
  untagged = each.value.untagged
}
