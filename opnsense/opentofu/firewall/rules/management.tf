resource "opnsense_firewall_filter" "management_to_gateway_ntp" {
  enabled     = true
  sequence    = 496
  description = "Management Network to Management Gateway (NTP)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      net  = var.interface_ips.management
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "management_to_gateway_icmp" {
  enabled     = true
  sequence    = 497
  description = "Management Network to Management Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "management_to_gateway_icmp6" {
  enabled     = true
  sequence    = 498
  description = "Management Network to Management Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "management_to_internet_ipv4" {
  enabled     = true
  sequence    = 546
  description = "Management Network to Internet (IPv4 TCP/UDP)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "management_to_internet_icmp" {
  enabled     = true
  sequence    = 546
  description = "Management Network to Internet (ICMPv4)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "management_to_internet_ipv6" {
  enabled     = true
  sequence    = 547
  description = "Management Network to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "management_to_internet_icmp6" {
  enabled     = true
  sequence    = 547
  description = "Management Network to Internet (ICMPv6)"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

resource "opnsense_firewall_filter" "management_ruckus_broadcast" {
  enabled     = true
  sequence    = 746
  description = "Ruckus APs to Broadcast"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "UDP"
    log         = false

    source = {
      net  = var.aliases.ruckus_aps
      port = "60000"
    }

    destination = {
      net  = "10.0.1.255"
      port = "60000"
    }
  }
}

resource "opnsense_firewall_filter" "proxmox_to_kube_platform_auth" {
  enabled     = true
  sequence    = 548
  description = "Management OIDC Clients to Platform Auth Gateway (HTTPS)."

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.proxmox
    }

    destination = {
      net  = var.aliases.kube_platform_auth
      port = "443"
    }
  }
}
