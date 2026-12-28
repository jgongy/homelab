resource "opnsense_firewall_filter" "administrators_to_gateways_icmp" {
  enabled     = true
  sequence    = 44
  description = "Administrators to WireGuard/Tailscale Gateways (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = "${var.interface_ips.wireguard},${var.interface_ips.tailscale}"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_gateways_icmp6" {
  enabled     = true
  sequence    = 45
  description = "Administrators to WireGuard/Tailscale Gateways (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = "${var.interface_ips.wireguard},${var.interface_ips.tailscale}"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_gateways_ntp" {
  enabled     = true
  sequence    = 46
  description = "Administrators to WireGuard/Tailscale Gateways (NTP)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = "${var.interface_ips.wireguard},${var.interface_ips.tailscale}"
      port = "123"
    }
  }
}

# IPv4-only: inet prevents !IPv4_Non_Global from matching internal IPv6 ULA VLANs; IPv6 egress is handled separately via !Internal_IPv6_Local and WAN NAT66.
resource "opnsense_firewall_filter" "administrators_to_internet" {
  enabled     = true
  sequence    = 47
  description = "Administrators to Internet (IPv4 TCP/UDP)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_internet_icmp" {
  enabled     = true
  sequence    = 47
  description = "Administrators to Internet (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_internet_ipv6" {
  enabled     = true
  sequence    = 48
  description = "Administrators to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_internet_icmp6" {
  enabled     = true
  sequence    = 48
  description = "Administrators to Internet (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_administrators" {
  enabled     = true
  sequence    = 49
  description = "Administrators to Administrators Network"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.administrators
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_primary" {
  enabled     = true
  sequence    = 52
  description = "Administrators to Primary Network"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.interfaces.primary
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_iot" {
  enabled     = true
  sequence    = 147
  description = "Administrators to IoT Network"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.interfaces.iot
    }
  }
}

# Preserve SSH across all of Management VLAN 99 so bare-metal Proxmox onboarding on DHCP / 10.0.1.250 keeps working.
resource "opnsense_firewall_filter" "administrators_to_management" {
  enabled     = true
  sequence    = 197
  description = "Administrators to Management Network (SSH Onboarding)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.interfaces.management
      port = "22"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_router" {
  enabled     = true
  sequence    = 198
  description = "Administrators to OPNsense Management Gateway (SSH/HTTPS)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.interface_ips.management
      port = var.aliases.ports_ssh_https
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_router_icmp" {
  enabled     = true
  sequence    = 199
  description = "Administrators to OPNsense Management Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_router_icmp6" {
  enabled     = true
  sequence    = 200
  description = "Administrators to OPNsense Management Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_proxmox" {
  enabled     = true
  sequence    = 201
  description = "Administrators to Proxmox Cluster (SSH/API)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.proxmox
      port = var.aliases.ports_proxmox_admin
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_proxmox_icmp" {
  enabled     = true
  sequence    = 202
  description = "Administrators to Proxmox Cluster (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.proxmox
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_proxmox_icmp6" {
  enabled     = true
  sequence    = 203
  description = "Administrators to Proxmox Cluster (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.proxmox
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_mikrotik" {
  enabled     = true
  sequence    = 204
  description = "Administrators to MikroTik Switch (Admin)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.mikrotik
      port = var.aliases.ports_mikrotik_admin
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_mikrotik_icmp" {
  enabled     = true
  sequence    = 205
  description = "Administrators to MikroTik Switch (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.mikrotik
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_mikrotik_icmp6" {
  enabled     = true
  sequence    = 206
  description = "Administrators to MikroTik Switch (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.mikrotik
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_ruckus" {
  enabled     = true
  sequence    = 207
  description = "Administrators to Ruckus APs (Admin)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.ruckus_aps
      port = var.aliases.ports_ruckus_admin
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_management_ruckus_icmp" {
  enabled     = true
  sequence    = 208
  description = "Administrators to Ruckus APs (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.ruckus_aps
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_software_icmp6" {
  enabled     = true
  sequence    = 246
  description = "Administrators to Software Network (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.interfaces.software
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_software" {
  enabled     = true
  sequence    = 247
  description = "Administrators to Software Network (SSH)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.interfaces.software
      port = "22"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_dns" {
  enabled     = true
  sequence    = 248
  description = "Administrators to Technitium DNS Servers (Admin)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.technitium
      port = var.aliases.ports_technitium_admin
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_dns_query" {
  enabled     = true
  sequence    = 249
  description = "Administrators to Technitium DNS Servers (DNS)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.technitium
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_lb_pool" {
  enabled     = true
  sequence    = 250
  description = "Administrators to Platform Kubernetes LoadBalancer VIP Pool (HTTP/HTTPS)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_platform_lb_pool
      port = var.aliases.ports_http_https
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_dns" {
  enabled     = true
  sequence    = 251
  description = "Administrators to Platform Kubernetes Technitium DNS"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_hcp_pool" {
  enabled     = true
  sequence    = 252
  description = "Administrators to Hosted Control Plane LoadBalancer VIP Pool (Kubernetes API)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "6443"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 253
  description = "Administrators to Tenant VPC LoadBalancer VIP Pool (HTTP/HTTPS)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_tenant_vip_pool
      port = var.aliases.ports_http_https
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_network_routing" {
  enabled     = true
  sequence    = 254
  description = "Administrators to Network Routing Nodes (SSH)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.haproxy
      port = "22"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_haproxy_anycast" {
  enabled     = true
  sequence    = 255
  description = "Administrators to Anycast HAProxy VIPs (HTTP/HTTPS/Omni)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = var.aliases.ports_haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_dns_icmp" {
  enabled     = true
  sequence    = 256
  description = "Administrators to Technitium DNS Servers (ICMPv4)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.technitium
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_dns_icmp6" {
  enabled     = true
  sequence    = 257
  description = "Administrators to Technitium DNS Servers (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.technitium
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_lb_pool_icmp6" {
  enabled     = true
  sequence    = 258
  description = "Administrators to Platform Kubernetes LoadBalancer VIP Pool (ICMPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.kube_platform_lb_pool
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_hcp_pool_icmp6" {
  enabled     = true
  sequence    = 259
  description = "Administrators to Hosted Control Plane LoadBalancer VIP Pool (ICMPv6)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.kube_hcp_pool
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_tenant_vip_pool_icmp6" {
  enabled     = true
  sequence    = 260
  description = "Administrators to Tenant VPC LoadBalancer VIP Pool (ICMPv6)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.kube_tenant_vip_pool
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_network_routing_icmp" {
  enabled     = true
  sequence    = 261
  description = "Administrators to Network Routing Nodes (ICMPv4)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_network_routing_icmp6" {
  enabled     = true
  sequence    = 262
  description = "Administrators to Network Routing Nodes (ICMPv6)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_haproxy_anycast_icmp" {
  enabled     = true
  sequence    = 263
  description = "Administrators to Anycast HAProxy VIPs (ICMPv4)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_haproxy_anycast_icmp6" {
  enabled     = true
  sequence    = 264
  description = "Administrators to Anycast HAProxy VIPs (ICMPv6)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_oci_talos" {
  enabled     = true
  sequence    = 265
  description = "Administrators to OCI Kubernetes Workers (Talos API)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_oci_wireguard
      port = "50000"
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_oci_icmp6" {
  enabled     = true
  sequence    = 266
  description = "Administrators to OCI Kubernetes Workers (ICMPv6)."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net = var.aliases.kube_oci_wireguard
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_api" {
  enabled     = true
  sequence    = 267
  description = "Administrators to Platform Kubernetes API VIP."

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      net  = var.aliases.kube_platform_api
      port = "6443"
    }
  }
}
