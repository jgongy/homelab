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

variable "incus_control_address" {
  description = "HTTPS API endpoint URL for the Operations Center-managed control Incus cluster."
  type        = string
  default     = "https://control.cluster.incus.internal.jackie.gg:8443"
}

variable "incus_compute_address" {
  description = "HTTPS API endpoint URL for the Operations Center-managed compute Incus cluster."
  type        = string
  default     = "https://compute.cluster.incus.internal.jackie.gg:8443"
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

variable "vyos_wan_mac" {
  description = "Shared WAN MAC address bound to VyOS eth1 on the active/passive routers."
  type        = string
  default     = "10:66:6a:9a:e2:a6"
}

variable "vyos_nodes" {
  description = "Map of VyOS router VM definitions deployed onto the control Incus cluster."
  type = map(object({
    target      = string
    node_offset = string
  }))
  default = {
    "vyos-00" = {
      target      = "beelink-eq14-00"
      node_offset = "2"
    }
    "vyos-01" = {
      target      = "beelink-eq14-01"
      node_offset = "3"
    }
  }
}

variable "debian_cloud_image" {
  description = "Incus VM image reference for Debian 13 cloud instances."
  type        = string
  default     = "images:debian/13/cloud"
}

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
    "technitium-00" = {
      target        = "hp-prodesk-600-00"
      bridge_parent = "lan0"
      ipv4_address  = "10.0.53.5/24"
      ipv6_address  = "fd0d:5283:9200:5300::5/64"
      peer_dns_v6   = "fd0d:5283:9200:5300::6"
    }
    "technitium-01" = {
      target        = "hp-prodesk-600-01"
      bridge_parent = "lan0"
      ipv4_address  = "10.0.53.6/24"
      ipv6_address  = "fd0d:5283:9200:5300::6/64"
      peer_dns_v6   = "fd0d:5283:9200:5300::5"
    }
  }
}
