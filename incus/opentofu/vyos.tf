locals {
  vyos_admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))
}

resource "incus_instance" "vyos" {
  for_each = var.vyos_nodes

  name    = each.key
  remote  = "control"
  image   = var.vyos_image_alias
  type    = "virtual-machine"
  target  = each.value.target
  running = true

  config = {
    "boot.autostart"          = "true"
    "boot.autostart.priority" = "100"
    "limits.cpu"              = "2"
    "limits.memory"           = "2GiB"
    "security.secureboot"     = "false"
    "cloud-init.user-data" = "#cloud-config\n${yamlencode({
      hostname = each.key
      users = [
        {
          name                = "admin"
          ssh_authorized_keys = [local.vyos_admin_ssh_public_key]
        }
      ]
      vyos_config_commands = [
        "delete system login user vyos",
        "set interfaces ethernet eth1 disable",
        "set protocols static route 10.0.30.0/24 next-hop 10.0.0.1 distance '200'",
        "set protocols static route6 fd0d:5283:9200:3000::/64 next-hop fd0d:5283:9200:1000::1 distance '200'",
        "set service ssh listen-address '10.0.0.${each.value.node_offset}'",
        "set service ssh listen-address 'fd0d:5283:9200:1000::${each.value.node_offset}'",
        "set service ssh disable-password-authentication"
      ]
    })}"
    "cloud-init.network-config" = yamlencode({
      version = 2
      ethernets = {
        eth0 = {
          dhcp4 = false
          dhcp6 = false
        }
        eth1 = {
          dhcp4 = false
          dhcp6 = false
        }
      }
      vlans = {
        "eth0.99" = {
          id   = 99
          link = "eth0"
          addresses = [
            "10.0.0.${each.value.node_offset}/23",
            "fd0d:5283:9200:1000::${each.value.node_offset}/64"
          ]
        }
      }
    })
  }

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
      size = "16GiB"
    }
  }

  device {
    name = "cloud-init"
    type = "disk"
    properties = {
      source = "cloud-init:config"
    }
  }

  device {
    name = "agent"
    type = "disk"
    properties = {
      source = "agent:config"
    }
  }

  device {
    name = "eth0"
    type = "nic"
    properties = {
      nictype       = "bridged"
      parent        = "lan0"
      "vlan.tagged" = "2,4,8,53,88,90,99"
    }
  }

  device {
    name = "eth1"
    type = "nic"
    properties = {
      nictype = "bridged"
      parent  = "wan0"
      hwaddr  = var.vyos_wan_mac
    }
  }
}
