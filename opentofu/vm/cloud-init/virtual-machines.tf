module "ssh_keys" {
  source = "./ssh-keys" # Path to your module
}

resource "proxmox_virtual_environment_vm" "this" {
  for_each = var.nodes

  node_name = each.value.host_node
  migrate   = each.value.migrate

  name        = each.key
  description = each.value.description
  tags        = each.value.tags
  vm_id       = each.value.vm_id

  agent {
    enabled = true
  }
  stop_on_destroy     = true
  reboot_after_update = each.value.reboot_after_update
  tablet_device       = each.value.tablet_device

  initialization {
    datastore_id        = each.value.datastore
    vendor_data_file_id = each.value.install_guest_agent ? "${each.value.snippets_datastore}:snippets/qemu-guest-agent-vendor.yaml" : null
    dynamic "dns" {
      for_each = length(var.network.dns_servers) > 0 ? [1] : []
      content {
        domain  = var.network.dns_domain
        servers = var.network.dns_servers
      }
    }
    ip_config {
      dynamic "ipv4" {
        for_each = each.value.ip_address != null ? [1] : []
        content {
          address = "${each.value.ip_address}/${each.value.ip_mask}"
          gateway = var.network.gateway
        }
      }
      ipv6 {
        address = each.value.ipv6_address != null ? "${each.value.ipv6_address}/${each.value.ipv6_mask}" : "dhcp"
        gateway = each.value.ipv6_address != null ? var.network.ipv6_gateway : null
      }
    }
    dynamic "ip_config" {
      for_each = each.value.additional_network_device
      content {
        ipv4 {
          address = "${ip_config.value.ip_address}/${ip_config.value.ip_mask}"
          gateway = ip_config.value.gateway
        }
        ipv6 {
          address = "dhcp"
        }
      }
    }
    user_account {
      username = var.image.username
      keys     = module.ssh_keys.parsed_ssh_keys
    }
  }

  cpu {
    cores = each.value.cpu_cores
    type  = each.value.cpu_type
  }

  memory {
    dedicated = each.value.ram.dedicated
    floating  = each.value.ram.floating
  }

  serial_device {
    device = each.value.display.device
  }

  vga {
    type = each.value.display.vga
  }

  disk {
    datastore_id = each.value.datastore
    import_from  = proxmox_download_file.this[each.key].id
    interface    = each.value.disk.interface
    discard      = "on"
    size         = each.value.disk.size
  }

  network_device {
    bridge  = var.network.bridge
    vlan_id = var.network.vlan
  }

  dynamic "network_device" {
    for_each = each.value.additional_network_device
    content {
      bridge  = network_device.value.bridge
      vlan_id = network_device.value.vlan
    }
  }

  lifecycle {
    ignore_changes = [disk[0].import_from]
  }
}
