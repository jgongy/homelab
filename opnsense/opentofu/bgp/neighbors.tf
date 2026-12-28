# FreeBSD BGP ECMP across multi-node Anycast/LoadBalancer peers depends on
# opnsense/opentofu/vm/vm.tf having cpu.cores >= 2 and LAN network_device.queues >= 2
# (alongside net.route.multipath=1 and maximumpaths=4 in opnsense/ansible/opnsense/vars.yaml),
# because FreeBSD vtnet caps active RX queues at mp_ncpus and sets flowid = rxq->vtnrx_id.
locals {
  kube_platform_bgp_asn = 64865

  kube_platform_ipv6_peers = {
    worker_00 = { ip = "fd0d:5283:9200:8800::11", description = "kube-platform worker-00 IPv6" }
    worker_01 = { ip = "fd0d:5283:9200:8800::12", description = "kube-platform worker-01 IPv6" }
    worker_02 = { ip = "fd0d:5283:9200:8800::13", description = "kube-platform worker-02 IPv6" }
  }

  kube_hcp_ipv6_peers = {
    hosted_control_plane_00 = { ip = "fd0d:5283:9200:8800::21", description = "kube-platform hosted-control-plane-00 IPv6." }
    hosted_control_plane_01 = { ip = "fd0d:5283:9200:8800::22", description = "kube-platform hosted-control-plane-01 IPv6." }
  }

  kube_platform_iap_ipv6_peers = {
    iap_00 = { ip = "fd0d:5283:9200:8800::41", description = "kube-platform iap-00 IPv6." }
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

  haproxy_anycast_bgp_asn = 64880

  haproxy_anycast_ipv4_peers = {
    haproxy_00 = { ip = "10.0.80.2", description = "network-routing-00 HAProxy and Jool NAT64 IPv4." }
    haproxy_01 = { ip = "10.0.80.3", description = "network-routing-01 HAProxy and Jool NAT64 IPv4." }
  }

  haproxy_anycast_ipv6_peers = {
    haproxy_00 = { ip = "fd0d:5283:9200:8000::2", description = "network-routing-00 HAProxy and Jool NAT64 IPv6." }
    haproxy_01 = { ip = "fd0d:5283:9200:8000::3", description = "network-routing-01 HAProxy and Jool NAT64 IPv6." }
  }

  kube_home_bgp_asn = 65201

  kube_home_ipv6_peers = {
    worker_00 = { ip = "fd0d:5283:9200:8900::11", description = "kube-home worker-00 IPv6." }
    worker_01 = { ip = "fd0d:5283:9200:8900::12", description = "kube-home worker-01 IPv6." }
    worker_02 = { ip = "fd0d:5283:9200:8900::13", description = "kube-home worker-02 IPv6." }
  }
}

resource "opnsense_quagga_bgp_neighbor" "kube_platform_v6" {
  for_each = local.kube_platform_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_platform_bgp_asn
  keep_alive      = 3
  hold_down       = 9
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_platform_lb_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}

resource "opnsense_quagga_bgp_neighbor" "kube_hcp_v6" {
  for_each = local.kube_hcp_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_platform_bgp_asn
  keep_alive      = 3
  hold_down       = 9
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_hcp_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}

resource "opnsense_quagga_bgp_neighbor" "kube_platform_iap_v6" {
  for_each = local.kube_platform_iap_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_platform_bgp_asn
  keep_alive      = 3
  hold_down       = 9
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_platform_iap_v6_in.id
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

resource "opnsense_quagga_bgp_neighbor" "kube_home_v6" {
  for_each = local.kube_home_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.kube_home_bgp_asn
  keep_alive      = 3
  hold_down       = 9
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.kube_home_lb_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}

resource "opnsense_quagga_bgp_neighbor" "haproxy_anycast_v4" {
  for_each = local.haproxy_anycast_ipv4_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.haproxy_anycast_bgp_asn
  keep_alive      = 10
  hold_down       = 30
  bfd             = true
  update_source   = "opt11"
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.haproxy_anycast_v4_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v4_out.id
}

resource "opnsense_quagga_bgp_neighbor" "haproxy_anycast_v6" {
  for_each = local.haproxy_anycast_ipv6_peers

  enabled         = true
  description     = each.value.description
  peer_ip         = each.value.ip
  remote_as       = local.haproxy_anycast_bgp_asn
  keep_alive      = 10
  hold_down       = 30
  bfd             = true
  prefix_list_in  = opnsense_quagga_bgp_prefixlist.haproxy_anycast_v6_in.id
  prefix_list_out = opnsense_quagga_bgp_prefixlist.deny_all_v6_out.id
}
