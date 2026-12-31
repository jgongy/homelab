locals {
  technitium_admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))
}

resource "incus_instance" "technitium" {
  for_each = var.technitium_nodes

  name    = each.key
  remote  = "compute"
  image   = var.debian_cloud_image
  type    = "virtual-machine"
  target  = each.value.target
  running = true

  config = {
    "boot.autostart"          = "true"
    "boot.autostart.priority" = "90"
    "limits.cpu"              = "1"
    "limits.memory"           = "1536MiB"
    "cloud-init.user-data" = "#cloud-config\n${yamlencode({
      hostname         = each.key
      fqdn             = "${each.key}.dns.internal.jackie.gg"
      manage_etc_hosts = true
      package_update   = true
      packages         = ["openssh-server"]
      write_files = [
        {
          path        = "/etc/ssh/sshd_config.d/99-homelab.conf"
          permissions = "0644"
          content     = "PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n"
        }
      ]
      users = [
        {
          name                = "admin"
          groups              = ["sudo"]
          shell               = "/bin/bash"
          sudo                = "ALL=(ALL) NOPASSWD:ALL"
          lock_passwd         = true
          ssh_authorized_keys = [local.technitium_admin_ssh_public_key]
        }
      ]
    })}"
    "cloud-init.network-config" = yamlencode({
      version = 2
      ethernets = {
        enp5s0 = {
          dhcp4     = false
          dhcp6     = false
          accept-ra = false
          addresses = [
            each.value.ipv4_address,
            each.value.ipv6_address,
          ]
          routes = [
            {
              to  = "0.0.0.0/0"
              via = "10.0.53.1"
            },
            {
              to  = "::/0"
              via = "fd0d:5283:9200:5300::1"
            },
          ]
          nameservers = {
            search = ["internal"]
            addresses = [
              "fd0d:5283:9200:53::53",
              "10.16.0.53",
              each.value.peer_dns_v6,
            ]
          }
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
      size = "8GiB"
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
    name = "eth0"
    type = "nic"
    properties = {
      nictype = "bridged"
      parent  = each.value.bridge_parent
      vlan    = "53"
    }
  }
}
