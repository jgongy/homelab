# IPv4-only: wg0 uses ULA IPv6 without public IPv6 egress, and inet prevents !RFC_1918 from matching other VLANs' IPv6 ULA subnets.
resource "opnsense_firewall_filter" "wireguard_to_internet" {
  enabled     = true
  sequence    = 47
  description = "WireGuard Network to Internet"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_primary" {
  enabled     = true
  sequence    = 52
  description = "WireGuard Network to Primary Network"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.primary
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_management" {
  enabled     = true
  sequence    = 197
  description = "WireGuard Network to Management Network"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.management
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_software" {
  enabled     = true
  sequence    = 247
  description = "WireGuard Network to Software Network"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.software
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_dns" {
  enabled     = true
  sequence    = 248
  description = "WireGuard Network to DNS Network"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.dns
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_dns_anycast" {
  enabled     = true
  sequence    = 249
  description = "WireGuard Network to Anycast DNS VIPs"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.aliases.dns_anycast
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_internal_lb_pool
  to   = opnsense_firewall_filter.wireguard_to_kube_platform_lb_pool
}

resource "opnsense_firewall_filter" "wireguard_to_kube_platform_lb_pool" {
  enabled     = true
  sequence    = 250
  description = "WireGuard Network to Platform Kubernetes LoadBalancer VIP Pool"

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.aliases.kube_platform_lb_pool
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_kube_tenant" {
  enabled     = true
  sequence    = 251
  description = "WireGuard Network to Tenant VPC Transit Network."

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.kube_tenant
    }
  }
}

moved {
  from = opnsense_firewall_filter.wireguard_to_kube_tenant_controller_pool
  to   = opnsense_firewall_filter.wireguard_to_kube_hcp_pool
}

resource "opnsense_firewall_filter" "wireguard_to_kube_hcp_pool" {
  enabled     = true
  sequence    = 252
  description = "WireGuard Network to Hosted Control Plane LoadBalancer VIP Pool."

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.aliases.kube_hcp_pool
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 253
  description = "WireGuard Network to Tenant VPC LoadBalancer VIP Pool."

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.aliases.kube_tenant_vip_pool
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_haproxy" {
  enabled     = true
  sequence    = 254
  description = "WireGuard Network to HAProxy Network."

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.interfaces.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "wireguard_to_haproxy_anycast" {
  enabled     = true
  sequence    = 255
  description = "WireGuard Network to Anycast HAProxy VIPs."

  interface = {
    interface = [var.interfaces.wireguard]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.wireguard
    }

    destination = {
      net = var.aliases.haproxy_anycast
    }
  }
}
