resource "proxmox_download_file" "talos_nocloud" {
  for_each = var.template_nodes

  node_name          = each.key
  content_type       = "import"
  datastore_id       = "local"
  file_name          = "talos-${var.talos_version}-${substr(var.talos_schematic, 0, 8)}-nocloud-amd64.qcow2"
  url                = "https://factory.talos.dev/image/${var.talos_schematic}/${var.talos_version}/nocloud-amd64.qcow2"
  checksum           = var.talos_qcow2_sha512
  checksum_algorithm = "sha512"
  overwrite          = false
}

resource "proxmox_virtual_environment_vm" "talos_nocloud" {
  for_each = var.template_nodes

  vm_id         = each.value
  node_name     = each.key
  name          = "talos-${replace(var.talos_version, ".", "-")}-nocloud"
  description   = "Declarative Talos ${var.talos_version} NoCloud template for Cluster API (CAPMOX)."
  template      = true
  started       = false
  on_boot       = false
  migrate       = false
  tablet_device = false
  pool_id       = "templates"
  tags          = sort(["talos", "nocloud", var.talos_version, each.key])
  bios          = "ovmf"
  machine       = "q35"
  scsi_hardware = "virtio-scsi-pci"

  agent {
    enabled = true
  }

  cpu {
    cores = 2
    type  = "host"
  }

  memory {
    dedicated = 4096
    floating  = 0
  }

  efi_disk {
    datastore_id      = "zfs-templates"
    type              = "4m"
    pre_enrolled_keys = false
  }

  disk {
    datastore_id = "zfs-templates"
    interface    = "scsi0"
    import_from  = proxmox_download_file.talos_nocloud[each.key].id
    ssd          = true
    discard      = "on"
    iothread     = true
    cache        = "none"
    aio          = "io_uring"
  }

  initialization {
    datastore_id = "zfs-templates"
    interface    = "ide2"
  }

  serial_device {}

  vga {
    type = "serial0"
  }

  network_device {
    bridge   = "vpctrunk"
    vlan_id  = 10
    model    = "virtio"
    firewall = false
  }

  lifecycle {
    replace_triggered_by = [
      proxmox_download_file.talos_nocloud[each.key].id,
    ]
  }
}
