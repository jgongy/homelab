variable "incus_config_dir" {
  description = "Optional override for the local Incus client configuration directory (empty uses OS default)."
  type        = string
  default     = ""
}

# TODO: Switch default remote and address to beelink-eq14-00 (https://10.0.1.201:8443) once migrated from Proxmox.
variable "incus_default_remote" {
  description = "Default Incus remote used when creating instances and volumes."
  type        = string
  default     = "beelink-eq14-01"
}

variable "incus_remote_address" {
  description = "HTTPS API endpoint URL for the default Incus cluster remote."
  type        = string
  default     = "https://10.0.1.202:8443"
}

variable "admin_ssh_public_key_file" {
  description = "Path to the administrator SSH public key provisioned on initial boot via cloud-init."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}

variable "vyos_image_alias" {
  description = "Incus VM image alias for the custom cloud-init VyOS Rolling build."
  type        = string
  default     = "vyos-rolling-cloud-init"
}

variable "debian_cloud_image" {
  description = "Incus VM image reference for Debian 13 cloud instances."
  type        = string
  default     = "images:debian/13/cloud"
}

# TODO: Add technitium-00 on hp-prodesk-600-00 once migrated from Proxmox.
variable "technitium_nodes" {
  description = "Map of Technitium Anycast DNS VM definitions keyed by instance name."
  type = map(object({
    target        = string
    bridge_parent = string
    ipv4_address  = string
    ipv6_address  = string
    peer_dns_v6   = string
  }))
  default = {
    "technitium-01" = {
      target        = "hp-prodesk-600-01"
      bridge_parent = "eno1"
      ipv4_address  = "10.0.53.6/24"
      ipv6_address  = "fd0d:5283:9200:5300::6/64"
      peer_dns_v6   = "fd0d:5283:9200:5300::5"
    }
  }
}
