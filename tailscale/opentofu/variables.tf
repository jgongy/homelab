variable "incus_control_address" {
  description = "HTTPS API endpoint URL for the Operations Center-managed control Incus cluster."
  type        = string
  default     = "https://control.cluster.incus.internal.jackie.gg:8443"
}

variable "tailscale_version" {
  description = "Upstream Tailscale container image version deployed onto Incus."
  type        = string
  default     = "1.106.4"
}

variable "tailscale_nodes" {
  description = "Map of redundant break-glass Tailscale subnet router OCI containers on control."
  type = map(object({
    target       = string
    ipv4_address = string
    ipv6_address = string
    auth_key_key = string
  }))
  default = {
    "tailscale-00" = {
      target       = "beelink-eq14-00"
      ipv4_address = "10.0.1.250/23"
      ipv6_address = "fd0d:5283:9200:1000::250/64"
      auth_key_key = "tailscale_00_auth_key"
    }
    "tailscale-01" = {
      target       = "beelink-eq14-01"
      ipv4_address = "10.0.1.251/23"
      ipv6_address = "fd0d:5283:9200:1000::251/64"
      auth_key_key = "tailscale_01_auth_key"
    }
  }
}
