moved {
  from = opnsense_firewall_filter.dns_to_gateway
  to   = opnsense_firewall_filter.dns_to_gateway_bgp
}

resource "opnsense_firewall_filter" "dns_to_gateway_bgp" {
  enabled     = true
  sequence    = 800
  description = "Technitium Nodes to DNS Gateway (BGP)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.technitium
    }

    destination = {
      net  = var.interface_ips.dns
      port = "179"
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_gateway_bfd" {
  enabled     = true
  sequence    = 801
  description = "Technitium Nodes to DNS Gateway (BFD)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.aliases.technitium
    }

    destination = {
      net  = var.interface_ips.dns
      port = "3784"
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_gateway_ntp" {
  enabled     = true
  sequence    = 802
  description = "DNS Network to DNS Gateway (NTP)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net  = var.interface_ips.dns
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_gateway_icmp" {
  enabled     = true
  sequence    = 803
  description = "DNS Network to DNS Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net = var.interface_ips.dns
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_gateway_icmp6" {
  enabled     = true
  sequence    = 804
  description = "DNS Network to DNS Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net = var.interface_ips.dns
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_haproxy" {
  enabled     = true
  sequence    = 810
  description = "Technitium Nodes to Anycast HAProxy VIPs (HTTPS)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.technitium
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = "443"
    }
  }
}

moved {
  from = opnsense_firewall_filter.dns_to_kube_internal_dns
  to   = opnsense_firewall_filter.dns_to_kube_platform_dns
}

resource "opnsense_firewall_filter" "dns_to_kube_platform_dns" {
  enabled     = true
  sequence    = 815
  description = "DNS Network to Platform Kubernetes DNS"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_internet_ipv4" {
  enabled     = true
  sequence    = 830
  description = "DNS Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_internet_ipv6" {
  enabled     = true
  sequence    = 831
  description = "DNS Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
