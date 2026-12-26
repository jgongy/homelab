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
  tablet_device       = false

  agent {
    enabled = true
  }

  operating_system {
    type = "l26"
  }

  cpu {
    # FreeBSD 14 vtnet caps active RX queues at mp_ncpus and stamps m_pkthdr.flowid
    # from the RX queue index (rxq->vtnrx_id); FreeBSD multipath selects nhops[flowid % n].
    # Keep cores >= 2 and LAN queues >= 2 (matching net.route.multipath=1 / BGP maximumpaths)
    # so 2-node ECMP BGP routes (e.g., Anycast/Kamaji) distribute across both nexthops.
    cores   = 2
    sockets = 1
    type    = "x86-64-v2-AES"
    units   = 500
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
    # Match cpu.cores = 2 so FreeBSD vtnet0 binds 2 RX queues for BGP ECMP hashing.
    queues = 2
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
