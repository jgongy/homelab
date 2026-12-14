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
  content     = ["fd0d:5283:9200:a000::24"]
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
  content     = ["fd0d:5283:9200:ca00::53"]
  description = "Platform Kubernetes Technitium DNS VIP"
}

resource "opnsense_firewall_alias" "internal_dns_resolvers" {
  name = "Internal_DNS_Resolvers"
  type = "host"
  content = [
    opnsense_firewall_alias.technitium.name,
    opnsense_firewall_alias.dns_anycast.name,
  ]
  description = "Internal Recursive DNS Servers Permitted External Queries (VLAN 53)"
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
  content     = ["10.0.0.15", "10.0.0.16"]
  description = "Ruckus Unleashed Master VIP and Access Points"
}

resource "opnsense_firewall_alias" "mikrotik" {
  name        = "MikroTik"
  type        = "host"
  content     = ["10.0.0.10", "fd0d:5283:9200:1000::81"]
  description = "MikroTik CRS304 Management Switch"
}

resource "opnsense_firewall_alias" "cert_sync" {
  name        = "CertSync"
  type        = "host"
  content     = ["fd0d:5283:9200:a000::25"]
  description = "CertSync Service VM"
}

resource "opnsense_firewall_alias" "omni" {
  name        = "Omni"
  type        = "host"
  content     = ["fd0d:5283:9200:a000::80"]
  description = "Sidero Omni"
}

resource "opnsense_firewall_alias" "openbao_operator" {
  name        = "OpenBao_Operator"
  type        = "host"
  content     = ["fd0d:5283:9200:a000::17"]
  description = "OpenBao Operator Auto-Unseal Node"
}

moved {
  from = opnsense_firewall_alias.kube_internal_lb_pool
  to   = opnsense_firewall_alias.kube_platform_lb_pool
}

resource "opnsense_firewall_alias" "kube_platform_lb_pool" {
  name        = "Kube_Platform_LB_Pool"
  type        = "network"
  content     = ["fd0d:5283:9200:ca00::/112"]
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
  content     = ["fd0d:5283:9200:ca01::/112"]
  description = "Hosted Control Plane BGP LoadBalancer VIP Pool."
}

resource "opnsense_firewall_alias" "kube_tenant_vip_pool" {
  name        = "Kube_Tenant_VIP_Pool"
  type        = "network"
  content     = ["fd0d:5283:9200:4100::/56"]
  description = "Tenant VPC Routed IPv6 ULA Subnets."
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
  content     = ["fd0d:5283:9200:ca00::11", "fd0d:5283:9200:ca00::12"]
  description = "Platform Kubernetes Tenant API Gateway VIPs (Harbor, Tenant OpenBao, and Forgejo)."
}

resource "opnsense_firewall_alias" "kube_platform_hcp" {
  name        = "Kube_Platform_HCP"
  type        = "host"
  content     = ["fd0d:5283:9200:c101::21", "fd0d:5283:9200:c101::22"]
  description = "Platform Kubernetes Hosted Control Plane Nodes."
}

resource "opnsense_firewall_alias" "kube_platform_bgp_speakers" {
  name = "Kube_Platform_BGP_Speakers"
  type = "host"
  content = [
    "fd0d:5283:9200:c101::11",
    "fd0d:5283:9200:c101::12",
    "fd0d:5283:9200:c101::13",
    "fd0d:5283:9200:c101::21",
    "fd0d:5283:9200:c101::22",
  ]
  description = "Platform Kubernetes Worker and HCP BGP Speakers (VLAN 23)"
}

resource "opnsense_firewall_alias" "kube_tenant_vpc_gateways" {
  name = "Kube_Tenant_VPC_Gateways"
  type = "host"
  content = [
    "fd0d:5283:9200:4000::11",
    "fd0d:5283:9200:4000::12",
    "fd0d:5283:9200:4000::21",
    "fd0d:5283:9200:4000::22",
  ]
  description = "Tenant VPC Gateway BGP and BFD Speakers (VLAN 40)"
}

resource "opnsense_firewall_alias" "kube_internal_oci_metrics" {
  name        = "Kube_Internal_OCI_Metrics"
  type        = "host"
  content     = ["fd0d:5283:9200:4101:ca00::22"]
  description = "Internal Kubernetes Isolated OCI Metrics Receiver VIP."
}

resource "opnsense_firewall_alias" "ports_http_https" {
  name        = "Ports_HTTP_HTTPS"
  type        = "port"
  content     = ["80", "443"]
  description = "HTTP and HTTPS ports"
}

resource "opnsense_firewall_alias" "ports_haproxy_anycast" {
  name        = "Ports_HAProxy_Anycast"
  type        = "port"
  content     = ["80", "443", "8100"]
  description = "HAProxy Anycast ports (HTTP redirect, TLS passthrough, and Omni Kubernetes proxy)"
}

resource "opnsense_firewall_alias" "ports_ssh_https" {
  name        = "Ports_SSH_HTTPS"
  type        = "port"
  content     = ["22", "443"]
  description = "SSH and HTTPS management ports"
}

resource "opnsense_firewall_alias" "ports_proxmox_admin" {
  name        = "Ports_Proxmox_Admin"
  type        = "port"
  content     = ["22", "8006"]
  description = "Proxmox SSH and direct WebGUI/API ports"
}

resource "opnsense_firewall_alias" "ports_mikrotik_admin" {
  name        = "Ports_MikroTik_Admin"
  type        = "port"
  content     = ["22", "443", "8291"]
  description = "MikroTik SSH, HTTPS, and WinBox administration ports"
}

resource "opnsense_firewall_alias" "ports_ruckus_admin" {
  name        = "Ports_Ruckus_Admin"
  type        = "port"
  content     = ["22", "80", "443"]
  description = "Ruckus SSH, HTTP, and HTTPS administration ports"
}

resource "opnsense_firewall_alias" "ports_technitium_admin" {
  name        = "Ports_Technitium_Admin"
  type        = "port"
  content     = ["22", "53443"]
  description = "Technitium SSH and HTTPS Admin API ports"
}

resource "opnsense_firewall_alias" "administrators" {
  name = "Administrators"
  type = "networkgroup"
  content = [
    "__${local.interfaces.wireguard}_network",
    "__${local.interfaces.tailscale}_network",
  ]
  description = "Administrator VPN Networks (WireGuard and Tailscale)"
}

# Dynamic IPv6 Host alias resolving a dedicated non-MAC suffix under the tracked
# DHCPv6-PD prefix on PRIMARY (opt1). Using dynipv6host filters strictly to global
# IPv6 addresses (ignoring link-local fe80:: and the ULA VIP on opt1) and updates
# automatically if the delegated prefix changes.
resource "opnsense_firewall_alias" "wireguard_nat66_source" {
  name        = "WireGuard_NAT66_Source"
  type        = "dynipv6host"
  interface   = local.interfaces.primary
  content     = ["::30:1"]
  description = "Dynamic global IPv6 source address for WireGuard Outbound NAT66"
}

resource "opnsense_firewall_alias" "internal_nat66_source" {
  name        = "Internal_NAT66_Source"
  type        = "dynipv6host"
  interface   = local.interfaces.primary
  content     = ["::66:1"]
  description = "Dynamic global IPv6 source address for internal ULA Outbound NAT66"
}

locals {
  nat64_reserved_ipv4_cidrs = [
    "0.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "224.0.0.0/4",
    "240.0.0.0/4",
  ]

  nat64_non_global_ipv4_cidrs = concat(
    tolist(opnsense_firewall_alias.rfc_1918.content),
    local.nat64_reserved_ipv4_cidrs,
  )

  nat64_non_global_ipv6_cidrs = [
    for cidr in local.nat64_non_global_ipv4_cidrs : (
      tonumber(split(".", split("/", cidr)[0])[0]) * 256 + tonumber(split(".", split("/", cidr)[0])[1]) == 0 &&
      tonumber(split(".", split("/", cidr)[0])[2]) * 256 + tonumber(split(".", split("/", cidr)[0])[3]) == 0
      ? "64:ff9b::/${tonumber(split("/", cidr)[1]) + 96}"
      : format(
        "64:ff9b::%x:%x/%d",
        tonumber(split(".", split("/", cidr)[0])[0]) * 256 + tonumber(split(".", split("/", cidr)[0])[1]),
        tonumber(split(".", split("/", cidr)[0])[2]) * 256 + tonumber(split(".", split("/", cidr)[0])[3]),
        tonumber(split("/", cidr)[1]) + 96,
      )
    )
  ]
}

resource "opnsense_firewall_alias" "ipv4_non_global" {
  name        = "IPv4_Non_Global"
  type        = "network"
  content     = local.nat64_non_global_ipv4_cidrs
  description = "RFC 1918 and non-global IPv4 ranges excluded from IPv4 internet rules"
}

resource "opnsense_firewall_alias" "nat64_non_global" {
  name        = "NAT64_Non_Global"
  type        = "network"
  content     = local.nat64_non_global_ipv6_cidrs
  description = "RFC 6052 64:ff9b::/96 embeddings of RFC 1918 and non-global IPv4 ranges"
}

moved {
  from = opnsense_firewall_alias.wireguard_ipv6_local
  to   = opnsense_firewall_alias.internal_ipv6_local
}

# Combines IPv6 ULA with all internal interface networks (including tracked DHCPv6-PD GUAs)
# so inverted IPv6 internet rules never bypass internal VLAN boundaries.
resource "opnsense_firewall_alias" "internal_ipv6_local" {
  name = "Internal_IPv6_Local"
  type = "networkgroup"
  content = concat(
    [
      opnsense_firewall_alias.ipv6_ula.name,
      opnsense_firewall_alias.nat64_non_global.name,
    ],
    [for iface in local.all_internal_interfaces : "__${iface}_network"],
  )
  description = "Private IPv6 ULA and internal interface networks excluded from IPv6 internet rules"
}
