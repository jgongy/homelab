resource "opnsense_interfaces_vip" "primary_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt1"
  network     = "fd0d:5283:9200:2000::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "management_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt4"
  network     = "fd0d:5283:9200:1000::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "software_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt7"
  network     = "fd0d:5283:9200:a000::1/64"
  description = "IPv6 ULA Subnet"
}
