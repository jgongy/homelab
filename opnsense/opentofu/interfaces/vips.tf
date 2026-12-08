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

moved {
  from = opnsense_interfaces_vip.kube_control_plane_internal_ipv6_ula
  to   = opnsense_interfaces_vip.kube_platform_control_plane_ipv6_ula
}

resource "opnsense_interfaces_vip" "kube_platform_control_plane_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt5"
  network     = "fd0d:5283:9200:c100::1/64"
  description = "IPv6 ULA Subnet"
}

moved {
  from = opnsense_interfaces_vip.kube_worker_plane_internal_ipv6_ula
  to   = opnsense_interfaces_vip.kube_platform_worker_ipv6_ula
}

resource "opnsense_interfaces_vip" "kube_platform_worker_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt6"
  network     = "fd0d:5283:9200:c101::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "dns_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt9"
  network     = "fd0d:5283:9200:5300::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "kube_tenant_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt10"
  network     = "fd0d:5283:9200:4000::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "haproxy_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt11"
  network     = "fd0d:5283:9200:8000::1/64"
  description = "IPv6 ULA Subnet"
}

resource "opnsense_interfaces_vip" "tailscale_ipv6_ula" {
  mode        = "ipalias"
  interface   = "opt12"
  network     = "fd0d:5283:9200:3478::1/64"
  description = "IPv6 ULA Subnet"
}
