resource "opnsense_firewall_filter" "primary_to_gateway_and_net" {
  enabled     = true
  sequence    = 41
  description = "Primary Network to Primary Gateway/Network"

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
      net = "${var.interfaces.primary},${var.interface_ips.primary}"
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_ipv4" {
  enabled     = true
  sequence    = 46
  description = "Primary Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.primary
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_internet_ipv6" {
  enabled     = true
  sequence    = 47
  description = "Primary Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.primary]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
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

resource "opnsense_firewall_filter" "primary_to_guest_gateway" {
  enabled     = true
  sequence    = 96
  description = "Primary Network to Guest Gateway"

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
      net = var.interface_ips.guest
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

resource "opnsense_firewall_filter" "primary_to_management" {
  enabled     = true
  sequence    = 196
  description = "Primary Network to Management Network"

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
      net = var.interfaces.management
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_software" {
  enabled     = true
  sequence    = 246
  description = "Primary Network to Software Network"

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
      net = var.interfaces.software
    }
  }
}

moved {
  from = opnsense_firewall_filter.primary_to_kube_control_plane_internal
  to   = opnsense_firewall_filter.primary_to_kube_platform_control_plane
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_control_plane" {
  enabled     = true
  sequence    = 256
  description = "Primary Network to Platform Kubernetes Control Plane"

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
      net = var.interfaces.kube_platform_control_plane
    }
  }
}

moved {
  from = opnsense_firewall_filter.primary_to_kube_worker_plane_internal
  to   = opnsense_firewall_filter.primary_to_kube_platform_worker
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_worker" {
  enabled     = true
  sequence    = 266
  description = "Primary Network to Platform Kubernetes Workers"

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
      net = var.interfaces.kube_platform_worker
    }
  }
}

moved {
  from = opnsense_firewall_filter.primary_to_kube_internal_lb_pool
  to   = opnsense_firewall_filter.primary_to_kube_platform_lb_pool
}

resource "opnsense_firewall_filter" "primary_to_kube_platform_lb_pool" {
  enabled     = true
  sequence    = 276
  description = "Primary Network to Platform Kubernetes LoadBalancer VIP Pool"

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
      net = var.aliases.kube_platform_lb_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns" {
  enabled     = true
  sequence    = 286
  description = "Primary Network to DNS Network"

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
      net = var.interfaces.dns
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_dns_anycast" {
  enabled     = true
  sequence    = 287
  description = "Primary Network to Anycast DNS VIPs"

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
      net = var.aliases.dns_anycast
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_tenant" {
  enabled     = true
  sequence    = 288
  description = "Primary Network to Tenant VPC Transit Network."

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
      net = var.interfaces.kube_tenant
    }
  }
}

moved {
  from = opnsense_firewall_filter.primary_to_kube_tenant_controller_pool
  to   = opnsense_firewall_filter.primary_to_kube_hcp_pool
}

resource "opnsense_firewall_filter" "primary_to_kube_hcp_pool" {
  enabled     = true
  sequence    = 289
  description = "Primary Network to Hosted Control Plane LoadBalancer VIP Pool."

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
      net = var.aliases.kube_hcp_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 290
  description = "Primary Network to Tenant VPC LoadBalancer VIP Pool."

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
      net = var.aliases.kube_tenant_vip_pool
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_haproxy" {
  enabled     = true
  sequence    = 291
  description = "Primary Network to HAProxy Network."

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
      net = var.interfaces.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "primary_to_haproxy_anycast" {
  enabled     = true
  sequence    = 292
  description = "Primary Network to Anycast HAProxy VIPs."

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
      net = var.aliases.haproxy_anycast
    }
  }
}
