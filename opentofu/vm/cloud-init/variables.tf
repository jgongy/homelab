variable "network" {
  description = "Network settings for the nodes."
  type = object({
    gateway      = optional(string, null)
    ipv6_gateway = optional(string, null)
    vlan         = number
    bridge       = string
    dns_domain   = optional(string, "internal")
    dns_servers  = optional(list(string), [])
  })
}

variable "nodes" {
  description = "Virtual machine configuration."
  type = map(object({
    host_node   = string
    description = optional(string, "")
    datastore   = string
    vm_id       = number
    migrate     = optional(bool, false)

    cpu_cores = number
    cpu_type  = string

    # Set dedicated and floating equal to enable ballooning.
    ram = object({
      dedicated = number
      floating  = optional(number, 0)
    })

    ip_address          = optional(string, null)
    ip_mask             = optional(number, null)
    ipv6_address        = optional(string, null)
    ipv6_mask           = optional(number, null)
    mac_address         = optional(string, "")
    install_guest_agent = optional(bool, false)
    snippets_datastore  = optional(string, "local")
    reboot_after_update = optional(bool, false)
    tablet_device       = optional(bool, false)

    display = object({
      device = optional(string, "socket")
      vga    = optional(string, "serial0")
    })

    disk = object({
      interface = optional(string, "virtio0")
      size      = number
    })

    tags = optional(list(string), [])

    additional_network_device = optional(list(object({
      gateway    = string
      vlan       = number
      bridge     = string
      ip_address = string
      ip_mask    = number
    })), [])

  }))
}

variable "image" {
  description = "Image"
  type = object({
    username     = string
    content_type = string
    datastore    = string

    url       = string
    file_name = string

    checksum           = optional(string, "")
    checksum_algorithm = optional(string, "")
  })
}
