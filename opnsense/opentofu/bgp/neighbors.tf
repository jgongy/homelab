locals {
  kube_platform_bgp_asn = 64865

  kube_platform_ipv4_peers = {
    worker_00 = { ip = "10.0.23.11", description = "kube-platform worker-00 IPv4" }
    worker_01 = { ip = "10.0.23.12", description = "kube-platform worker-01 IPv4" }
    worker_02 = { ip = "10.0.23.13", description = "kube-platform worker-02 IPv4" }
    tenant_00 = { ip = "10.0.23.21", description = "kube-platform tenant-00 IPv4" }
    tenant_01 = { ip = "10.0.23.22", description = "kube-platform tenant-01 IPv4" }
  }

  kube_platform_ipv6_peers = {
    worker_00 = { ip = "fd0d:5283:9200:c101::11", description = "kube-platform worker-00 IPv6" }
    worker_01 = { ip = "fd0d:5283:9200:c101::12", description = "kube-platform worker-01 IPv6" }
    worker_02 = { ip = "fd0d:5283:9200:c101::13", description = "kube-platform worker-02 IPv6" }
    tenant_00 = { ip = "fd0d:5283:9200:c101::21", description = "kube-platform tenant-00 IPv6" }
    tenant_01 = { ip = "fd0d:5283:9200:c101::22", description = "kube-platform tenant-01 IPv6" }
  }

  dns_anycast_bgp_asn = 64853

  dns_anycast_ipv4_peers = {
    technitium_00 = { ip = "10.0.53.5", description = "technitium-00 DNS Anycast IPv4" }
    technitium_01 = { ip = "10.0.53.6", description = "technitium-01 DNS Anycast IPv4" }
  }

  dns_anycast_ipv6_peers = {
    technitium_00 = { ip = "fd0d:5283:9200:5300::5", description = "technitium-00 DNS Anycast IPv6" }
    technitium_01 = { ip = "fd0d:5283:9200:5300::6", description = "technitium-01 DNS Anycast IPv6" }
  }
}

moved {
  from = opnsense_quagga_bgp_neighbor.kube_internal_v4
  to   = opnsense_quagga_bgp_neighbor.kube_platform_v4
}

resource "opnsense_quagga_bgp_neighbor" "kube_platform_v4" {
  for_each = local.kube_platform_ipv4_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_platform_bgp_asn
  keep_alive      = 30
  hold_down       = 90
  update_source   = "opt6"
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_platform_lb_v4_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v4_out.id
}

moved {
  from = opnsense_quagga_bgp_neighbor.kube_internal_v6
  to   = opnsense_quagga_bgp_neighbor.kube_platform_v6
}

resource "opnsense_quagga_bgp_neighbor" "kube_platform_v6" {
  for_each = local.kube_platform_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_platform_bgp_asn
  keep_alive      = 30
  hold_down       = 90
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_platform_lb_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}

resource "opnsense_quagga_bgp_neighbor" "dns_anycast_v4" {
  for_each = local.dns_anycast_ipv4_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.dns_anycast_bgp_asn
  keep_alive      = 10
  hold_down       = 30
  bfd             = true
  update_source   = "opt9"
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.dns_anycast_v4_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v4_out.id
}

resource "opnsense_quagga_bgp_neighbor" "dns_anycast_v6" {
  for_each = local.dns_anycast_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.dns_anycast_bgp_asn
  keep_alive      = 10
  hold_down       = 30
  bfd             = true
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.dns_anycast_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}
