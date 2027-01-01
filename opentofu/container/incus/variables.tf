variable "remote" {
  description = "Default Incus remote where containers are created."
  type        = string
  default     = "control"
}

variable "project" {
  description = "Default Incus project where containers are created."
  type        = string
  default     = "infrastructure"
}

variable "image" {
  description = "Incus container image reference for Debian cloud system containers."
  type        = string
  default     = "images:debian/13/cloud"
}

variable "admin_ssh_public_key_file" {
  description = "Path to the administrator SSH public key provisioned on initial boot via cloud-init."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}

variable "storage_pool" {
  description = "Incus storage pool backing each container root disk."
  type        = string
  default     = "local"
}

variable "dns_servers" {
  description = "DNS resolver addresses written to cloud-init network config."
  type        = list(string)
  default     = ["fd0d:5283:9200:53::53"]
}

variable "nic" {
  description = "Default eth0 NIC configuration applied to all containers."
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
  description = "Map of Incus Debian system containers keyed by instance name."
  type = map(object({
    target             = string
    fqdn               = string
    cpu                = optional(number, 1)
    memory             = optional(string, "1GiB")
    disk_size          = optional(string, "8GiB")
    autostart_priority = optional(number, 80)
    nesting            = optional(bool, false)
    ipv4_address       = optional(string)
    ipv4_gateway       = optional(string)
    ipv6_address       = string
    ipv6_gateway       = string
  }))
}
