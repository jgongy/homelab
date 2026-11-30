locals {
  kube_internal_bgp_asn = 64865

  kube_internal_ipv4_peers = {
    worker_00 = { ip = "10.0.23.11", description = "kube-internal worker-00 IPv4" }
    worker_01 = { ip = "10.0.23.12", description = "kube-internal worker-01 IPv4" }
    worker_02 = { ip = "10.0.23.13", description = "kube-internal worker-02 IPv4" }
  }

  kube_internal_ipv6_peers = {
    worker_00 = { ip = "fd0d:5283:9200:c101::11", description = "kube-internal worker-00 IPv6" }
    worker_01 = { ip = "fd0d:5283:9200:c101::12", description = "kube-internal worker-01 IPv6" }
    worker_02 = { ip = "fd0d:5283:9200:c101::13", description = "kube-internal worker-02 IPv6" }
  }
}

resource "opnsense_quagga_bgp_neighbor" "kube_internal_v4" {
  for_each = local.kube_internal_ipv4_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_internal_bgp_asn
  keep_alive      = 30
  hold_down       = 90
  update_source   = "opt6"
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_internal_lb_v4_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v4_out.id
}

resource "opnsense_quagga_bgp_neighbor" "kube_internal_v6" {
  for_each = local.kube_internal_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_internal_bgp_asn
  keep_alive      = 30
  hold_down       = 90
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_internal_lb_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}
