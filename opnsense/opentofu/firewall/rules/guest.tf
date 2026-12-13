resource "opnsense_firewall_filter" "guest_to_internet_ipv4" {
  enabled     = true
  sequence    = 396
  description = "Guest Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      invert = true
      net    = var.aliases.ipv4_non_global
    }
  }
}

resource "opnsense_firewall_filter" "guest_to_internet_ipv6" {
  enabled     = true
  sequence    = 397
  description = "Guest Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

moved {
  from = opnsense_firewall_filter.guest_to_gateway
  to   = opnsense_firewall_filter.guest_to_gateway_ntp
}

resource "opnsense_firewall_filter" "guest_to_gateway_ntp" {
  enabled     = true
  sequence    = 446
  description = "Guest Network to Guest Gateway (NTP)"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      net  = var.interface_ips.guest
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "guest_to_gateway_icmp" {
  enabled     = true
  sequence    = 447
  description = "Guest Network to Guest Gateway (ICMPv4)"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "ICMP"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      net = var.interface_ips.guest
    }
  }
}

resource "opnsense_firewall_filter" "guest_to_gateway_icmp6" {
  enabled     = true
  sequence    = 448
  description = "Guest Network to Guest Gateway (ICMPv6)"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      net = var.interface_ips.guest
    }
  }
}
