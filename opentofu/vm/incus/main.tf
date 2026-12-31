locals {
  admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))

  node_nic = {
    for name, config in var.nodes :
    name => [for n in [config.nic, var.nic] : n if n != null][0]
  }

  node_dns_servers = {
    for name, config in var.nodes :
    name => [for servers in [config.dns_servers, var.dns_servers] : servers if servers != null][0]
  }
}

resource "incus_instance" "vm" {
  for_each = var.nodes

  name    = each.key
  remote  = each.value.remote
  project = coalesce(each.value.project, var.project)
  image   = var.image
  type    = "virtual-machine"
  target  = each.value.target
  running = true

  config = {
    "boot.autostart"          = "true"
    "boot.autostart.priority" = tostring(each.value.autostart_priority)
    "limits.cpu"              = tostring(each.value.cpu)
    "limits.memory"           = each.value.memory
    "cloud-init.user-data" = "#cloud-config\n${yamlencode({
      hostname         = each.key
      fqdn             = each.value.fqdn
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
          ssh_authorized_keys = [local.admin_ssh_public_key]
        }
      ]
    })}"
    "cloud-init.network-config" = yamlencode({
      version = 2
      ethernets = {
        (each.value.interface) = merge(
          {
            dhcp4     = false
            dhcp6     = false
            accept-ra = false
            addresses = compact([each.value.ipv4_address, each.value.ipv6_address])
            routes = concat(
              [for gw in compact([each.value.ipv4_gateway]) : { to = "0.0.0.0/0", via = gw }],
              [{ to = "::/0", via = each.value.ipv6_gateway }],
            )
            nameservers = {
              search    = var.dns_search
              addresses = local.node_dns_servers[each.key]
            }
          },
          {
            for k, v in { mtu = try(coalesce(each.value.mtu, var.mtu), null) } :
            k => v if v != null
          },
        )
      }
    })
  }

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = var.storage_pool
      size = each.value.disk_size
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
      for k, v in {
        network = local.node_nic[each.key].network
        nictype = local.node_nic[each.key].nictype
        parent  = local.node_nic[each.key].parent
        vlan    = local.node_nic[each.key].vlan
      } : k => v if v != null
    }
  }
}
