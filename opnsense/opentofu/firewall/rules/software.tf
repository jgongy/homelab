resource "opnsense_firewall_filter" "software_to_internet_ipv6" {
  enabled     = true
  sequence    = 597
  description = "Software Network to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "software_to_internet_icmp6" {
  enabled     = true
  sequence    = 597
  description = "Software Network to Internet (ICMPv6)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

resource "opnsense_firewall_filter" "cert_sync_to_opnsense_api" {
  enabled     = true
  sequence    = 645
  description = "CertSync to OPNsense API via Software Gateway VIP (HTTPS)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.cert_sync
    }

    destination = {
      net  = var.interface_ips.software
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "software_to_gateway_ntp" {
  enabled     = true
  sequence    = 646
  description = "Software Network to Software Gateway (NTP)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      net  = var.interface_ips.software
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "software_to_gateway_icmp6" {
  enabled     = true
  sequence    = 647
  description = "Software Network to Software Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      net = var.interface_ips.software
    }
  }
}

resource "opnsense_firewall_filter" "software_to_haproxy" {
  enabled     = true
  sequence    = 697
  description = "Software Network to Anycast HAProxy VIPs (HTTPS)."

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "software_to_kube_platform_auth" {
  enabled     = true
  sequence    = 698
  description = "Software OIDC Clients to Platform Auth Gateway (HTTPS)."

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = "${var.aliases.openbao},${var.aliases.omni}"
    }

    destination = {
      net  = var.aliases.kube_platform_auth
      port = "443"
    }
  }
}
