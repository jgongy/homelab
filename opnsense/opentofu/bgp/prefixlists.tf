resource "opnsense_quagga_bgp_prefixlist" "kube_internal_lb_v4_in" {
  enabled     = true
  name        = "KUBE_INTERNAL_LB_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.16.0/26 le 32"
  description = "Permit kube-internal IPv4 LoadBalancer VIPs"
}

resource "opnsense_quagga_bgp_prefixlist" "kube_internal_lb_v6_in" {
  enabled     = true
  name        = "KUBE_INTERNAL_WORKER_LB_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:ca00::/120 le 128"
  description = "Permit kube-internal worker IPv6 LoadBalancer VIPs"
}

resource "opnsense_quagga_bgp_prefixlist" "deny_all_v4_out" {
  enabled     = true
  name        = "DENY_ALL_V4_OUT"
  number      = 10
  ip_version  = "IPv4"
  action      = "deny"
  network     = "0.0.0.0/0 le 32"
  description = "Deny all outbound IPv4 BGP advertisements"
}

resource "opnsense_quagga_bgp_prefixlist" "deny_all_v6_out" {
  enabled     = true
  name        = "DENY_ALL_V6_OUT"
  number      = 10
  ip_version  = "IPv6"
  action      = "deny"
  network     = "::/0 le 128"
  description = "Deny all outbound IPv6 BGP advertisements"
}

resource "opnsense_quagga_bgp_prefixlist" "dns_anycast_v4_in" {
  enabled     = true
  name        = "DNS_ANYCAST_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.0.53/32"
  description = "Permit DNS IPv4 Anycast VIP"
}

resource "opnsense_quagga_bgp_prefixlist" "dns_anycast_v6_in" {
  enabled     = true
  name        = "DNS_ANYCAST_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:53::53/128"
  description = "Permit DNS IPv6 Anycast VIP"
}
