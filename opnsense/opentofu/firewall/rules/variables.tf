variable "interfaces" {
  description = "Map of human-readable interface names to OPNsense interface identifiers."
  type        = map(string)
}

variable "interface_ips" {
  description = "Map of human-readable interface names to OPNsense interface IP tokens."
  type        = map(string)
}

variable "all_internal_interfaces" {
  description = "List of all internal OPNsense interface identifiers."
  type        = list(string)
}

variable "dns_anycast_interfaces" {
  description = "List of internal OPNsense interface identifiers permitted to query VLAN 53 Anycast DNS."
  type        = list(string)
}

variable "categories" {
  description = "Map of OPNsense firewall category UUIDs."
  type        = map(string)
}

variable "aliases" {
  description = "Map of OPNsense firewall alias names."
  type        = map(string)
}
