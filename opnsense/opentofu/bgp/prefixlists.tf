moved {
  from = opnsense_quagga_bgp_prefixlist.kube_internal_lb_v4_in
  to   = opnsense_quagga_bgp_prefixlist.kube_platform_lb_v4_in
}

resource "opnsense_quagga_bgp_prefixlist" "kube_platform_lb_v4_in" {
  enabled     = true
  name        = "KUBE_PLATFORM_LB_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.16.0/24 le 32"
  description = "Permit kube-platform IPv4 LoadBalancer VIPs"
}

moved {
  from = opnsense_quagga_bgp_prefixlist.kube_internal_lb_v6_in
  to   = opnsense_quagga_bgp_prefixlist.kube_platform_lb_v6_in
}

resource "opnsense_quagga_bgp_prefixlist" "kube_platform_lb_v6_in" {
  enabled     = true
  name        = "KUBE_PLATFORM_LB_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:ca00::/112 le 128"
  description = "Permit kube-platform worker IPv6 LoadBalancer VIPs"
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

moved {
  from = opnsense_quagga_bgp_prefixlist.kube_tenant_controller_v4_in
  to   = opnsense_quagga_bgp_prefixlist.kube_hcp_v4_in
}

resource "opnsense_quagga_bgp_prefixlist" "kube_hcp_v4_in" {
  enabled     = true
  name        = "KUBE_HCP_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.17.0/24 le 32"
  description = "Permit Kamaji hosted control plane IPv4 LoadBalancer VIPs."
}

moved {
  from = opnsense_quagga_bgp_prefixlist.kube_tenant_controller_v6_in
  to   = opnsense_quagga_bgp_prefixlist.kube_hcp_v6_in
}

resource "opnsense_quagga_bgp_prefixlist" "kube_hcp_v6_in" {
  enabled     = true
  name        = "KUBE_HCP_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:ca01::/112 le 128"
  description = "Permit Kamaji hosted control plane IPv6 LoadBalancer VIPs."
}

resource "opnsense_quagga_bgp_prefixlist" "vpc_int_v4_in" {
  enabled     = true
  name        = "VPC_INT_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.32.0/24 le 32"
  description = "Permit vpcint IPv4 LoadBalancer VIPs."
}

resource "opnsense_quagga_bgp_prefixlist" "vpc_int_v6_in" {
  enabled     = true
  name        = "VPC_INT_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:4101::/64 le 128"
  description = "Permit vpcint IPv6 ULA subnet."
}

resource "opnsense_quagga_bgp_prefixlist" "vpc_dmz_v4_in" {
  enabled     = true
  name        = "VPC_DMZ_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.33.0/24 le 32"
  description = "Permit vpcdmz IPv4 LoadBalancer VIPs."
}

resource "opnsense_quagga_bgp_prefixlist" "vpc_dmz_v6_in" {
  enabled     = true
  name        = "VPC_DMZ_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:4102::/64 le 128"
  description = "Permit vpcdmz IPv6 ULA subnet."
}

resource "opnsense_quagga_bgp_prefixlist" "haproxy_anycast_v4_in" {
  enabled     = true
  name        = "HAPROXY_ANYCAST_V4_IN"
  number      = 10
  ip_version  = "IPv4"
  action      = "permit"
  network     = "10.16.0.80/32"
  description = "Permit HAProxy IPv4 Anycast VIP."
}

resource "opnsense_quagga_bgp_prefixlist" "haproxy_anycast_v6_in" {
  enabled     = true
  name        = "HAPROXY_ANYCAST_V6_IN"
  number      = 10
  ip_version  = "IPv6"
  action      = "permit"
  network     = "fd0d:5283:9200:80::80/128"
  description = "Permit HAProxy IPv6 Anycast VIP."
}

resource "opnsense_quagga_bgp_prefixlist" "nat64_v6_in" {
  enabled     = true
  name        = "HAPROXY_ANYCAST_V6_IN"
  number      = 20
  ip_version  = "IPv6"
  action      = "permit"
  network     = "64:ff9b::/96"
  description = "Permit Jool NAT64 well-known IPv6 prefix from network-routing nodes."
}
