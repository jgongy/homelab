resource "opnsense_firewall_filter" "kube_platform_to_gateway_icmp6" {
  enabled     = true
  sequence    = 300
  description = "Platform Kubernetes to Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net = var.interface_ips.kube_platform
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_gateway_ntp" {
  enabled     = true
  sequence    = 301
  description = "Platform Kubernetes to Gateway (NTP)"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net  = var.interface_ips.kube_platform
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_gateway_bgp" {
  enabled     = true
  sequence    = 302
  description = "Platform Kubernetes BGP Speakers to Gateway (BGP)"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_bgp_speakers
    }

    destination = {
      net  = var.interface_ips.kube_platform
      port = "179"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_iap_to_opnsense_https" {
  enabled     = true
  sequence    = 305
  description = "Platform Kubernetes IAP Workers to OPNsense WebGUI (HTTPS)."

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_iap_workers
    }

    destination = {
      net  = var.interface_ips.management
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_https" {
  enabled     = true
  sequence    = 320
  description = "Platform Kubernetes to Omni HTTPS"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net  = var.aliases.omni
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_machine_api" {
  enabled     = true
  sequence    = 325
  description = "Platform Kubernetes to Omni Machine API"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net  = var.aliases.omni
      port = "8090-8093"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_siderolink" {
  enabled     = true
  sequence    = 330
  description = "Platform Kubernetes to Omni SideroLink WireGuard"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net  = var.aliases.omni
      port = "50180"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_haproxy_https" {
  enabled     = true
  sequence    = 335
  description = "Platform Kubernetes to HAProxy HTTPS"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_workers_to_kube_tenant_vip_pool" {
  enabled     = true
  sequence    = 341
  description = "Platform Kubernetes Worker Nodes to Tenant LoadBalancer VIP Pool (HTTPS)."

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_workers
    }

    destination = {
      net  = var.aliases.kube_tenant_vip_pool
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_ipv6" {
  enabled     = true
  sequence    = 346
  description = "Platform Kubernetes to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_icmp6" {
  enabled     = true
  sequence    = 346
  description = "Platform Kubernetes to Internet (ICMPv6)"

  interface = {
    interface = [var.interfaces.kube_platform]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.kube_platform
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
