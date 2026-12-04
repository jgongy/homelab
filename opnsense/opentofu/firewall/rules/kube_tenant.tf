resource "opnsense_firewall_filter" "kube_tenant_to_gateway_bgp" {
  enabled     = true
  sequence    = 350
  description = "Tenant VPC Transit to Gateway eBGP."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.interface_ips.kube_tenant
      port = "179"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_icmp" {
  enabled     = true
  sequence    = 351
  description = "Tenant VPC Transit to Gateway ICMP."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net = var.interface_ips.kube_tenant
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_icmp6" {
  enabled     = true
  sequence    = 352
  description = "Tenant VPC Transit to Gateway ICMPv6."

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

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_bfd" {
  enabled     = true
  sequence    = 353
  description = "Tenant VPC Transit to Gateway BFD."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      net  = var.interface_ips.kube_tenant
      port = "3784"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_gateway_ntp" {
  enabled     = true
  sequence    = 354
  description = "Tenant VPCs to Gateway NTP."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      net  = var.interface_ips.kube_tenant
      port = "123"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_tenant_to_tenant_controller_apiserver
  to   = opnsense_firewall_filter.kube_tenant_to_hcp_apiserver
}

resource "opnsense_firewall_filter" "kube_tenant_to_hcp_apiserver" {
  enabled     = true
  sequence    = 355
  description = "Tenant VPCs to Kamaji Hosted Control Plane API Server."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      net  = var.aliases.kube_hcp_pool
      port = "6443"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_tenant_to_tenant_controller_konnectivity
  to   = opnsense_firewall_filter.kube_tenant_to_hcp_konnectivity
}

resource "opnsense_firewall_filter" "kube_tenant_to_hcp_konnectivity" {
  enabled     = true
  sequence    = 356
  description = "Tenant VPCs to Kamaji Hosted Control Plane Konnectivity."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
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
  description = "Tenant VPCs to Kamaji Talos CSR Signer."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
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
  description = "Tenant VPCs to Platform Tenant API Gateway."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      net  = var.aliases.kube_platform_tenant_api
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_egress_proxy" {
  enabled     = true
  sequence    = 359
  description = "Tenant VPCs to Platform Allowlisted Egress Proxy."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      net  = var.aliases.kube_platform_egress_proxy
      port = "3128"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_platform_dns" {
  enabled     = true
  sequence    = 360
  description = "Tenant VPCs to Platform Technitium DNS."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_internet_ipv4" {
  enabled     = true
  sequence    = 365
  description = "Tenant VPCs to Internet (IPv4)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.kube_tenant
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "kube_tenant_to_internet_ipv6" {
  enabled     = true
  sequence    = 366
  description = "Tenant VPCs to Internet (IPv6)."

  interface = {
    interface = [var.interfaces.kube_tenant]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = "${var.interfaces.kube_tenant},${var.aliases.kube_tenant_vpc_ula}"
    }

    destination = {
      invert = true
      net    = var.aliases.ipv6_ula
    }
  }
}
