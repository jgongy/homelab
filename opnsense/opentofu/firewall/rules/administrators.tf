resource "opnsense_firewall_filter" "administrators_to_gateways" {
  enabled     = true
  sequence    = 46
  description = "Administrators to WireGuard/Tailscale Gateways"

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
      net = "${var.interface_ips.wireguard},${var.interface_ips.tailscale}"
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_internet
  to   = opnsense_firewall_filter.administrators_to_internet
}

# IPv4-only: inet prevents !RFC_1918 from matching internal IPv6 ULA VLANs; IPv6 egress is handled separately via !Internal_IPv6_Local and WAN NAT66.
resource "opnsense_firewall_filter" "administrators_to_internet" {
  enabled     = true
  sequence    = 47
  description = "Administrators to Internet"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.administrators
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_internet_ipv6
  to   = opnsense_firewall_filter.administrators_to_internet_ipv6
}

resource "opnsense_firewall_filter" "administrators_to_internet_ipv6" {
  enabled     = true
  sequence    = 48
  description = "Administrators to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.wireguard, var.interfaces.tailscale]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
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

moved {
  from = opnsense_firewall_filter.wireguard_to_primary
  to   = opnsense_firewall_filter.administrators_to_primary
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

moved {
  from = opnsense_firewall_filter.wireguard_to_management
  to   = opnsense_firewall_filter.administrators_to_management
}

resource "opnsense_firewall_filter" "administrators_to_management" {
  enabled     = true
  sequence    = 197
  description = "Administrators to Management Network"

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
      net = var.interfaces.management
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_software
  to   = opnsense_firewall_filter.administrators_to_software
}

resource "opnsense_firewall_filter" "administrators_to_software" {
  enabled     = true
  sequence    = 247
  description = "Administrators to Software Network"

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
      net = var.interfaces.software
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_dns
  to   = opnsense_firewall_filter.administrators_to_dns
}

resource "opnsense_firewall_filter" "administrators_to_dns" {
  enabled     = true
  sequence    = 248
  description = "Administrators to DNS Network"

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
      net = var.interfaces.dns
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_dns_anycast
  to   = opnsense_firewall_filter.administrators_to_dns_anycast
}

resource "opnsense_firewall_filter" "administrators_to_dns_anycast" {
  enabled     = true
  sequence    = 249
  description = "Administrators to Anycast DNS VIPs"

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
      net = var.aliases.dns_anycast
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_platform_lb_pool
  to   = opnsense_firewall_filter.administrators_to_kube_platform_lb_pool
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_lb_pool" {
  enabled     = true
  sequence    = 250
  description = "Administrators to Platform Kubernetes LoadBalancer VIP Pool"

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
      net = var.aliases.kube_platform_lb_pool
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_tenant
  to   = opnsense_firewall_filter.administrators_to_kube_tenant
}

resource "opnsense_firewall_filter" "administrators_to_kube_tenant" {
  enabled     = true
  sequence    = 251
  description = "Administrators to Tenant VPC Transit Network."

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
      net = var.interfaces.kube_tenant
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_hcp_pool
  to   = opnsense_firewall_filter.administrators_to_kube_hcp_pool
}

resource "opnsense_firewall_filter" "administrators_to_kube_hcp_pool" {
  enabled     = true
  sequence    = 252
  description = "Administrators to Hosted Control Plane LoadBalancer VIP Pool."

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
      net = var.aliases.kube_hcp_pool
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_tenant_vip_pool
  to   = opnsense_firewall_filter.administrators_to_kube_tenant_vip_pool
}

resource "opnsense_firewall_filter" "administrators_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 253
  description = "Administrators to Tenant VPC LoadBalancer VIP Pool."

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
      net = var.aliases.kube_tenant_vip_pool
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_haproxy
  to   = opnsense_firewall_filter.administrators_to_haproxy
}

moved {
  from = opnsense_firewall_filter.administrators_to_haproxy
  to   = opnsense_firewall_filter.administrators_to_network_routing
}

resource "opnsense_firewall_filter" "administrators_to_network_routing" {
  enabled     = true
  sequence    = 254
  description = "Administrators to Network Routing Network."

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
      net = var.interfaces.haproxy
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_haproxy_anycast
  to   = opnsense_firewall_filter.administrators_to_haproxy_anycast
}

resource "opnsense_firewall_filter" "administrators_to_haproxy_anycast" {
  enabled     = true
  sequence    = 255
  description = "Administrators to Anycast HAProxy VIPs."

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
      net = var.aliases.haproxy_anycast
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_control_plane" {
  enabled     = true
  sequence    = 257
  description = "Administrators to Platform Kubernetes Control Plane"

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
      net = var.interfaces.kube_platform_control_plane
    }
  }
}

resource "opnsense_firewall_filter" "administrators_to_kube_platform_worker" {
  enabled     = true
  sequence    = 267
  description = "Administrators to Platform Kubernetes Workers"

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
      net = var.interfaces.kube_platform_worker
    }
  }
}
