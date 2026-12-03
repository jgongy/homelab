resource "proxmox_virtual_environment_vm" "opnsense" {
  vm_id     = 125
  name      = "opnsense-0"
  node_name = "beelink-eq14-1"

  # Managed by Proxmox HA (ha-group-OPNSense); never auto-migrate or auto-reboot mid-apply.
  migrate             = false
  on_boot             = true
  protection          = true
  started             = true
  stop_on_destroy     = true
  reboot_after_update = false

  agent {
    enabled = true
  }

  operating_system {
    type = "l26"
  }

  cpu {
    cores   = 1
    sockets = 1
    type    = "x86-64-v2-AES"
    numa    = false
  }

  memory {
    dedicated = 2048
    floating  = 0
  }

  scsi_hardware = "virtio-scsi-single"

  disk {
    datastore_id = "local-zfs"
    file_format  = "raw"
    interface    = "scsi0"
    iothread     = true
    size         = 16
  }

  cdrom {
    interface = "ide2"
    file_id   = "none"
  }

  boot_order = ["scsi0", "ide2", "net0"]

  # LAN
  network_device {
    bridge      = "vmbr0"
    firewall    = true
    mac_address = "BC:24:11:78:20:5A"
    model       = "virtio"
  }

  # WAN
  network_device {
    bridge      = "vmbr1"
    firewall    = true
    mac_address = "BC:24:11:52:9D:03"
    model       = "virtio"
  }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [node_name]
  }
}
