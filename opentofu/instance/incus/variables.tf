variable "type" {
  description = "Incus instance type ('virtual-machine' or 'container')."
  type        = string
  default     = "virtual-machine"

  validation {
    condition     = contains(["virtual-machine", "container"], var.type)
    error_message = "type must be 'virtual-machine' or 'container'."
  }
}

variable "remote" {
  description = "Default Incus remote where instances are created unless overridden per node."
  type        = string
  default     = "control"
}

variable "project" {
  description = "Default Incus project where instances are created unless overridden per node."
  type        = string
  default     = "infrastructure"
}

variable "image" {
  description = "Incus image reference for Debian cloud instances."
  type        = string
  default     = "images:debian/13/cloud"
}

variable "admin_ssh_public_key_file" {
  description = "Path to the administrator SSH public key provisioned on initial boot via cloud-init."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}

variable "storage_pool" {
  description = "Incus storage pool backing each instance root disk."
  type        = string
  default     = "local"
}

variable "dns_search" {
  description = "DNS search domains written to cloud-init network config."
  type        = list(string)
  default     = ["internal"]
}

variable "dns_servers" {
  description = "Default DNS resolver addresses written to cloud-init network config."
  type        = list(string)
  default     = ["fd0d:5283:9200:53::53"]
}

variable "nic" {
  description = "Default eth0 NIC configuration applied to all instances unless overridden per node."
  type = object({
    network = optional(string)
    nictype = optional(string)
    parent  = optional(string)
    vlan    = optional(string)
  })
  default = {
    network = "infrastructure"
  }
}

variable "nodes" {
  description = "Map of Incus Debian instances keyed by instance name."
  type = map(object({
    remote             = optional(string)
    target             = string
    project            = optional(string)
    fqdn               = string
    cpu                = optional(number, 1)
    memory             = optional(string, "1GiB")
    disk_size          = optional(string, "8GiB")
    autostart_priority = optional(number, 80)
    nesting            = optional(bool, false)
    interface          = optional(string)
    ipv4_address       = optional(string)
    ipv4_gateway       = optional(string)
    ipv6_address       = string
    ipv6_gateway       = string
    dns_servers        = optional(list(string))
    nic = optional(object({
      network = optional(string)
      nictype = optional(string)
      parent  = optional(string)
      vlan    = optional(string)
    }))
  }))
}
