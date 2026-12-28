resource "opnsense_firewall_filter" "kube_tenant_to_gateway_bgp" {
  enabled     = true
  sequence    = 350
  description = "Tenant Kubernetes BGP Speakers to Gateway (BGP)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_home_bgp_speakers
    }

    destination = {
      net  = var.interface_ips.kube_tenant
      port = "179"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_icmp6" {
  enabled     = true
  sequence    = 352
  description = "Tenant Kubernetes to Gateway (ICMPv6)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net = var.interface_ips.kube_tenant
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_ntp" {
  enabled     = true
  sequence    = 354
  description = "Tenant Kubernetes to Gateway (NTP)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.interface_ips.kube_tenant
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_hcp_apiserver" {
  enabled     = true
  sequence    = 355
  description = "Tenant Kubernetes to Hosted Control Plane API Server."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "6443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_hcp_konnectivity" {
  enabled     = true
  sequence    = 356
  description = "Tenant Kubernetes to Hosted Control Plane Konnectivity."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "8132"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_hcp_talos_csr" {
  enabled     = true
  sequence    = 357
  description = "Tenant Kubernetes to Hosted Control Plane CSR Signer."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "50001"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_platform_api" {
  enabled     = true
  sequence    = 358
  description = "Tenant Kubernetes to Platform Tenant API Gateway."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.aliases.kube_platform_tenant_api
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_platform_dns" {
  enabled     = true
  sequence    = 360
  description = "Tenant Kubernetes to Platform DNS."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_internet_ipv6" {
  enabled     = true
  sequence    = 366
  description = "Tenant Kubernetes Egress Gateways to Internet (IPv6 TCP/UDP)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.kube_home_egress_gateways
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_internet_icmp6" {
  enabled     = true
  sequence    = 366
  description = "Tenant Kubernetes Egress Gateways to Internet (ICMPv6)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.aliases.kube_home_egress_gateways
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
