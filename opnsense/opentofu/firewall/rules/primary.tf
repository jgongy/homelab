resource "opnsense_firewall_filter" "primary_to_gateway_ntp" {
  enabled     = true
  sequence    = 41
  description = "Primary Network to Primary Gateway (NTP)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.interface_ips.primary
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_gateway_icmp" {
  enabled     = true
  sequence    = 42
  description = "Primary Network to Primary Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.interface_ips.primary
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_gateway_icmp6" {
  enabled     = true
  sequence    = 43
  description = "Primary Network to Primary Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.interface_ips.primary
    }
  }
}

# IPv4 hairpin WireGuard (wanip:51820) passes via primary_to_internet_ipv4;
# IPv6 WireGuard (opt1ip:51820) needs an explicit pass rule because Internal_IPv6_Local excludes __opt1_network.
resource "opnsense_firewall_filter" "primary_to_wireguard_ipv6" {
  enabled     = true
  sequence    = 44
  description = "Primary Network to WireGuard VPN (IPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.interface_ips.primary
      port = "51820"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_ipv4" {
  enabled     = true
  sequence    = 46
  description = "Primary Network to Internet (IPv4 TCP/UDP)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_icmp" {
  enabled     = true
  sequence    = 46
  description = "Primary Network to Internet (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_ipv6" {
  enabled     = true
  sequence    = 47
  description = "Primary Network to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_icmp6" {
  enabled     = true
  sequence    = 47
  description = "Primary Network to Internet (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_iot" {
  enabled     = true
  sequence    = 146
  description = "Primary Network to IoT Network"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.interfaces.iot
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_router" {
  enabled     = true
  sequence    = 196
  description = "Primary Network to OPNsense Management Gateway (SSH/HTTPS)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.interface_ips.management
      port = var.aliases.ports_ssh_https
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_router_icmp" {
  enabled     = true
  sequence    = 197
  description = "Primary Network to OPNsense Management Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_router_icmp6" {
  enabled     = true
  sequence    = 198
  description = "Primary Network to OPNsense Management Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_proxmox" {
  enabled     = true
  sequence    = 199
  description = "Primary Network to Proxmox Cluster (SSH/API)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.proxmox
      port = var.aliases.ports_proxmox_admin
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_proxmox_icmp" {
  enabled     = true
  sequence    = 200
  description = "Primary Network to Proxmox Cluster (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.proxmox
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_proxmox_icmp6" {
  enabled     = true
  sequence    = 201
  description = "Primary Network to Proxmox Cluster (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.proxmox
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_mikrotik" {
  enabled     = true
  sequence    = 202
  description = "Primary Network to MikroTik Switch (Admin)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.mikrotik
      port = var.aliases.ports_mikrotik_admin
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_mikrotik_icmp" {
  enabled     = true
  sequence    = 203
  description = "Primary Network to MikroTik Switch (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.mikrotik
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_mikrotik_icmp6" {
  enabled     = true
  sequence    = 204
  description = "Primary Network to MikroTik Switch (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.mikrotik
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_ruckus" {
  enabled     = true
  sequence    = 205
  description = "Primary Network to Ruckus APs (Admin)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.ruckus_aps
      port = var.aliases.ports_ruckus_admin
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_management_ruckus_icmp" {
  enabled     = true
  sequence    = 206
  description = "Primary Network to Ruckus APs (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.ruckus_aps
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_lb_pool" {
  enabled     = true
  sequence    = 276
  description = "Primary Network to Platform Kubernetes LoadBalancer VIP Pool (HTTP/HTTPS)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.kube_platform_lb_pool
      port = var.aliases.ports_http_https
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_lb_pool_icmp6" {
  enabled     = true
  sequence    = 277
  description = "Primary Network to Platform Kubernetes LoadBalancer VIP Pool (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.kube_platform_lb_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_dns" {
  enabled     = true
  sequence    = 278
  description = "Primary Network to Platform Kubernetes Technitium DNS"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns_query" {
  enabled     = true
  sequence    = 283
  description = "Primary Network to Technitium DNS Servers (DNS)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.technitium
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns_icmp" {
  enabled     = true
  sequence    = 284
  description = "Primary Network to Technitium DNS Servers (ICMPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.technitium
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns_icmp6" {
  enabled     = true
  sequence    = 285
  description = "Primary Network to Technitium DNS Servers (ICMPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.technitium
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns" {
  enabled     = true
  sequence    = 286
  description = "Primary Network to Technitium DNS Servers (Admin)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.technitium
      port = var.aliases.ports_technitium_admin
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_hcp_pool_icmp6" {
  enabled     = true
  sequence    = 288
  description = "Primary Network to Hosted Control Plane LoadBalancer VIP Pool (ICMPv6)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.kube_hcp_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_hcp_pool" {
  enabled     = true
  sequence    = 289
  description = "Primary Network to Hosted Control Plane LoadBalancer VIP Pool (Kubernetes API)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "6443"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 290
  description = "Primary Network to Tenant VPC LoadBalancer VIP Pool (HTTP/HTTPS)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.kube_tenant_vip_pool
      port = var.aliases.ports_http_https
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_network_routing" {
  enabled     = true
  sequence    = 291
  description = "Primary Network to Network Routing Nodes (SSH)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.haproxy
      port = "22"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_haproxy_anycast" {
  enabled     = true
  sequence    = 292
  description = "Primary Network to Anycast HAProxy VIPs (HTTP/HTTPS/Omni)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = var.aliases.ports_haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_tenant_vip_pool_icmp6" {
  enabled     = true
  sequence    = 293
  description = "Primary Network to Tenant VPC LoadBalancer VIP Pool (ICMPv6)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.kube_tenant_vip_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_network_routing_icmp" {
  enabled     = true
  sequence    = 294
  description = "Primary Network to Network Routing Nodes (ICMPv4)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_network_routing_icmp6" {
  enabled     = true
  sequence    = 295
  description = "Primary Network to Network Routing Nodes (ICMPv6)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_haproxy_anycast_icmp" {
  enabled     = true
  sequence    = 296
  description = "Primary Network to Anycast HAProxy VIPs (ICMPv4)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_haproxy_anycast_icmp6" {
  enabled     = true
  sequence    = 297
  description = "Primary Network to Anycast HAProxy VIPs (ICMPv6)."

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      net = var.aliases.haproxy_anycast
    }
  }
}
