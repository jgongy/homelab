locals {
  admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))
}

resource "incus_instance" "container" {
  for_each = var.nodes

  name    = each.key
  remote  = var.remote
  project = var.project
  image   = var.image
  type    = "container"
  target  = each.value.target
  running = true

  config = merge(
    {
      "boot.autostart"          = "true"
      "boot.autostart.priority" = tostring(each.value.autostart_priority)
      "limits.cpu"              = tostring(each.value.cpu)
      "limits.memory"           = each.value.memory
      "cloud-init.user-data" = "#cloud-config\n${yamlencode({
        hostname       = each.key
        fqdn           = each.value.fqdn
        package_update = true
        packages       = ["openssh-server"]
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
          eth0 = {
            dhcp4     = false
            dhcp6     = false
            accept-ra = false
            addresses = compact([each.value.ipv4_address, each.value.ipv6_address])
            routes = concat(
              [for gw in compact([each.value.ipv4_gateway]) : { to = "0.0.0.0/0", via = gw }],
              [{ to = "::/0", via = each.value.ipv6_gateway }],
            )
            nameservers = {
              search    = ["internal"]
              addresses = var.dns_servers
            }
          }
        }
      })
    },
    each.value.nesting ? { "security.nesting" = "true" } : {},
  )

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
    name = "eth0"
    type = "nic"
    properties = {
      for k, v in var.nic : k => v if v != null
    }
  }
}
