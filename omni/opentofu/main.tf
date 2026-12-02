module "debian" {
  source = "../../opentofu/vm/cloud-init"

  providers = {
    proxmox = proxmox
  }

  network = {
    gateway      = "10.0.14.1"
    ipv6_gateway = "fd0d:5283:9200:a000::1"
    vlan         = 14
    bridge       = "vmbr0"
    dns_servers  = ["fd0d:5283:9200:53::53", "10.16.0.53", "10.0.0.5"]
  }

  nodes = {
    "omni-00" = {
      host_node   = "hp-prodesk-600-3"
      description = "Sidero Omni Talos and Kubernetes Control Plane"
      datastore   = "local-zfs"
      vm_id       = 14080

      cpu_cores = 4
      cpu_type  = "x86-64-v2-AES"

      ram = {
        dedicated = 4096
        floating  = 4096
      }

      ip_address          = "10.0.14.80"
      ip_mask             = 24
      ipv6_address        = "fd0d:5283:9200:a000::80"
      ipv6_mask           = 64
      install_guest_agent = true

      display = {
        device = "socket"
        vga    = "serial0"
      }

      disk = {
        interface = "virtio0"
        size      = 64 # in GiB
      }
    }
  }

  image = {
    username           = "admin"
    datastore          = "local"
    content_type       = "import"
    url                = "https://cloud.debian.org/images/cloud/trixie/20250811-2201/debian-13-genericcloud-amd64-20250811-2201.qcow2"
    file_name          = "debian-13-genericcloud-amd64-for_omni.qcow2"
    checksum           = "3a49caa6824dc4d567ab604ebddba34dfd3224b972ee6d10703e31f32d0262ae87d775fb8a952e3f0938962d316ce2f228ae52a8732bbe4def7869dd1b5e4e33"
    checksum_algorithm = "sha512"
  }
}
