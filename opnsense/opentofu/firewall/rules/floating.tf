moved {
  from = opnsense_firewall_filter.dns_allow_external_for_internal
  to   = opnsense_firewall_filter.dns_allow_external_for_internal_ipv4
}

resource "opnsense_firewall_filter" "dns_allow_external_for_internal_ipv4" {
  enabled     = true
  sequence    = 3
  description = "Enable External DNS for Internal DNS Servers (IPv4)"

  interface = {
    interface = var.all_internal_interfaces
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.internal_dns_resolvers
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
      port   = "53"
    }
  }
}

resource "opnsense_firewall_filter" "dns_allow_external_for_internal_ipv6" {
  enabled     = true
  sequence    = 4
  description = "Enable External DNS for Internal DNS Servers (IPv6)"

  interface = {
    interface = var.all_internal_interfaces
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.aliases.internal_dns_resolvers
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = "53"
    }
  }
}

resource "opnsense_firewall_filter" "dns_block_external" {
  enabled     = true
  sequence    = 6
  description = "Block External DNS Resolution"

  interface = {
    interface = var.all_internal_interfaces
  }

  filter = {
    action      = "block"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      invert = true
      net    = var.aliases.internal_dns
      port   = "53"
    }
  }
}

resource "opnsense_firewall_filter" "block_internal_to_wanip" {
  enabled     = true
  sequence    = 7
  description = "Block Internal Networks to WAN IP (IPv4)"

  interface = {
    interface = var.all_internal_interfaces
  }

  filter = {
    action      = "block"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      net = var.interface_ips.wan
    }
  }
}

resource "opnsense_firewall_filter" "dns_allow_anycast" {
  enabled     = true
  sequence    = 51
  description = "Internal DNS (Anycast)"

  interface = {
    interface = var.dns_anycast_interfaces
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = "any"
    }

    destination = {
      net  = var.aliases.dns_anycast
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "casting_chromecast_tcp" {
  enabled     = true
  sequence    = 1546
  categories  = [var.categories.casting]
  description = "Chromecast Primary/Guest to IoT"

  interface = {
    interface = [
      var.interfaces.guest,
      var.interfaces.primary,
    ]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = true

    source = {
      net  = "${var.interfaces.guest},${var.interfaces.primary}"
      port = "32768-60999"
    }

    destination = {
      net  = var.interfaces.iot
      port = "8009"
    }
  }
}

resource "opnsense_firewall_filter" "casting_chromecast_udp" {
  enabled     = true
  sequence    = 1646
  categories  = [var.categories.casting]
  description = "Chromecast Primary/Guest to IoT"

  interface = {
    interface = [
      var.interfaces.guest,
      var.interfaces.primary,
    ]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "UDP"
    log         = true

    source = {
      net  = "${var.interfaces.guest},${var.interfaces.primary}"
      port = "32768-60999"
    }

    destination = {
      net  = var.interfaces.iot
      port = "32768-60999"
    }
  }
}

resource "opnsense_firewall_filter" "casting_airplay_tcp_7000" {
  enabled     = true
  sequence    = 1746
  categories  = [var.categories.casting]
  description = "Airplay Primary/Guest to IoT"

  interface = {
    interface = [
      var.interfaces.guest,
      var.interfaces.primary,
    ]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = true

    source = {
      net  = "${var.interfaces.guest},${var.interfaces.primary}"
      port = "49152-65535"
    }

    destination = {
      net  = var.interfaces.iot
      port = "7000"
    }
  }
}

resource "opnsense_firewall_filter" "casting_airplay_tcp_ephemeral" {
  enabled     = true
  sequence    = 1846
  categories  = [var.categories.casting]
  description = "Airplay Primary/Guest to IoT"

  interface = {
    interface = [
      var.interfaces.guest,
      var.interfaces.primary,
    ]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = true

    source = {
      net  = "${var.interfaces.guest},${var.interfaces.primary}"
      port = "32768-60999"
    }

    destination = {
      net  = var.interfaces.iot
      port = "32768-60999"
    }
  }
}
