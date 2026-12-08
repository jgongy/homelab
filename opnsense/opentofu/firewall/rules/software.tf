resource "opnsense_firewall_filter" "software_to_internet_ipv4" {
  enabled     = true
  sequence    = 596
  description = "Software Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "software_to_internet_ipv6" {
  enabled     = true
  sequence    = 597
  description = "Software Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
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

resource "opnsense_firewall_filter" "software_to_gateway" {
  enabled     = true
  sequence    = 646
  description = "Software Network to Software Gateway"

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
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
  description = "Software Network to HAProxy."

  interface = {
    interface = [var.interfaces.software]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.software
    }

    destination = {
      net = "${var.aliases.haproxy},${var.aliases.haproxy_anycast}"
    }
  }
}
