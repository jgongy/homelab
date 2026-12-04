resource "opnsense_firewall_alias" "haproxy" {
  name    = "HAProxy"
  type    = "host"
  content = ["10.0.80.2", "10.0.80.3", "fd0d:5283:9200:8000::2", "fd0d:5283:9200:8000::3"]
}

resource "opnsense_firewall_alias" "haproxy_anycast" {
  name        = "HAProxy_Anycast"
  type        = "host"
  content     = ["10.16.0.80", "fd0d:5283:9200:80::80"]
  description = "Anycast HAProxy VIPs"
}

resource "opnsense_firewall_alias" "certmate" {
  name        = "CertMate"
  type        = "host"
  content     = ["10.0.14.24", "fd0d:5283:9200:a000::24"]
  description = "CertMate Server"
}

resource "opnsense_firewall_alias" "technitium" {
  name        = "Technitium"
  type        = "host"
  content     = ["fd0d:5283:9200:5300::5", "fd0d:5283:9200:5300::6", "10.0.53.5", "10.0.53.6"]
  description = "Technitium DNS Servers"
}

resource "opnsense_firewall_alias" "dns_anycast" {
  name        = "DNS_Anycast"
  type        = "host"
  content     = ["10.16.0.53", "fd0d:5283:9200:53::53"]
  description = "Anycast DNS VIPs"
}

moved {
  from = opnsense_firewall_alias.kube_internal_dns
  to   = opnsense_firewall_alias.kube_platform_dns
}

resource "opnsense_firewall_alias" "kube_platform_dns" {
  name        = "Kube_Platform_DNS"
  type        = "host"
  content     = ["fd0d:5283:9200:ca00::53", "10.16.16.53"]
  description = "Platform Kubernetes Technitium DNS VIPs"
}

resource "opnsense_firewall_alias" "internal_dns" {
  name = "Internal_DNS"
  type = "host"
  content = [
    opnsense_firewall_alias.technitium.name,
    opnsense_firewall_alias.dns_anycast.name,
    opnsense_firewall_alias.kube_platform_dns.name,
  ]
}

resource "opnsense_firewall_alias" "openbao" {
  name = "OpenBao"
  type = "host"
  content = [
    "10.0.14.10",
    "10.0.14.11",
    "10.0.14.12",
    "fd0d:5283:9200:a000::10",
    "fd0d:5283:9200:a000::11",
    "fd0d:5283:9200:a000::12",
  ]
  description = "OpenBao Cluster"
}

resource "opnsense_firewall_alias" "proxmox" {
  name = "Proxmox"
  type = "host"
  content = [
    "10.0.1.201",
    "10.0.1.202",
    "10.0.1.203",
    "10.0.1.204",
    "10.0.1.205",
    "10.0.1.206",
    "fd0d:5283:9200:1000::201",
    "fd0d:5283:9200:1000::202",
    "fd0d:5283:9200:1000::203",
    "fd0d:5283:9200:1000::204",
    "fd0d:5283:9200:1000::205",
    "fd0d:5283:9200:1000::206",
  ]
  description = "Proxmox Hosts"
}

resource "opnsense_firewall_alias" "rfc_1918" {
  name = "RFC_1918"
  type = "network"
  content = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
  ]
  description = "Private IP Address Range"
}

resource "opnsense_firewall_alias" "ruckus_aps" {
  name        = "Ruckus_APs"
  type        = "host"
  content     = ["10.0.0.16"]
  description = "Ruckus Access Points"
}

resource "opnsense_firewall_alias" "omni" {
  name        = "Omni"
  type        = "host"
  content     = ["10.0.14.80", "fd0d:5283:9200:a000::80"]
  description = "Sidero Omni"
}

moved {
  from = opnsense_firewall_alias.kube_internal_lb_pool
  to   = opnsense_firewall_alias.kube_platform_lb_pool
}

resource "opnsense_firewall_alias" "kube_platform_lb_pool" {
  name        = "Kube_Platform_LB_Pool"
  type        = "network"
  content     = ["10.16.16.0/26", "fd0d:5283:9200:ca00::/120"]
  description = "Platform Kubernetes BGP LoadBalancer VIP Pool"
}

resource "opnsense_firewall_alias" "ipv6_ula" {
  name        = "IPv6_ULA"
  type        = "network"
  content     = ["fc00::/7"]
  description = "Private IPv6 Unique Local Address Range"
}

moved {
  from = opnsense_firewall_alias.kube_tenant_controller_pool
  to   = opnsense_firewall_alias.kube_hcp_pool
}

resource "opnsense_firewall_alias" "kube_hcp_pool" {
  name        = "Kube_HCP_Pool"
  type        = "network"
  content     = ["10.16.16.128/26", "fd0d:5283:9200:ca01::/120"]
  description = "Hosted Control Plane BGP LoadBalancer VIP Pool."
}

resource "opnsense_firewall_alias" "kube_tenant_vip_pool" {
  name        = "Kube_Tenant_VIP_Pool"
  type        = "network"
  content     = ["10.16.32.0/20", "fd0d:5283:9200:4100::/56"]
  description = "Tenant VPC Routed IPv4 LoadBalancer VIP and IPv6 ULA Subnets."
}

resource "opnsense_firewall_alias" "kube_tenant_vpc_ula" {
  name        = "Kube_Tenant_VPC_ULA"
  type        = "network"
  content     = ["fd0d:5283:9200:4100::/56"]
  description = "Tenant VPC IPv6 ULA Subnets."
}

resource "opnsense_firewall_alias" "kube_platform_tenant_api" {
  name        = "Kube_Platform_Tenant_API"
  type        = "host"
  content     = ["10.16.16.11", "fd0d:5283:9200:ca00::11"]
  description = "Platform Kubernetes Tenant API Gateway VIPs (Harbor and Tenant OpenBao)."
}

resource "opnsense_firewall_alias" "kube_platform_egress_proxy" {
  name        = "Kube_Platform_Egress_Proxy"
  type        = "host"
  content     = ["10.16.16.12", "fd0d:5283:9200:ca00::12"]
  description = "Platform Kubernetes Allowlisted Egress Proxy VIPs."
}
