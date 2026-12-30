# TODO: Add vyos-00 on beelink-eq14-00 once the second IncusOS host is provisioned.

locals {
  vyos_admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))

  vyos_01_cloud_init_user_data = "#cloud-config\n${yamlencode({
    hostname = "vyos-01"
    users = [
      {
        name                = "admin"
        ssh_authorized_keys = [local.vyos_admin_ssh_public_key]
      }
    ]
    vyos_config_commands = [
      "delete system login user vyos",
      "set service ssh listen-address '10.0.0.3'",
      "set service ssh listen-address 'fd0d:5283:9200:1000::3'",
      "set service ssh disable-password-authentication"
    ]
  })}"

  vyos_01_cloud_init_network_config = yamlencode({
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
          "10.0.0.3/23",
          "fd0d:5283:9200:1000::3/64"
        ]
      }
    }
  })
}

resource "incus_instance" "vyos_01" {
  name    = "vyos-01"
  image   = var.vyos_image_alias
  type    = "virtual-machine"
  target  = "beelink-eq14-01"
  running = true

  config = {
    "boot.autostart"            = "true"
    "boot.autostart.priority"   = "100"
    "limits.cpu"                = "2"
    "limits.memory"             = "2GiB"
    "security.secureboot"       = "false"
    "cloud-init.user-data"      = local.vyos_01_cloud_init_user_data
    "cloud-init.network-config" = local.vyos_01_cloud_init_network_config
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
      nictype = "bridged"
      parent  = "enp1s0"
      vlan    = "none"
      # TODO: Remove transitional Proxmox VLANs 14, 80, and 3478 after migrating workloads to Incus OVN.
      "vlan.tagged" = "2,4,8,14,53,80,90,99,3478"
    }
  }

  device {
    name = "eth1"
    type = "nic"
    properties = {
      nictype = "bridged"
      parent  = "enp2s0"
    }
  }
}
