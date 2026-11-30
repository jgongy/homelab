resource "opnsense_firewall_filter" "guest_to_internet" {
  enabled     = true
  sequence    = 396
  description = "Guest Network to Internet"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "guest_to_gateway" {
  enabled     = true
  sequence    = 446
  description = "Guest Network to Guest Gateway"

  interface = {
    interface = [var.interfaces.guest]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.guest
    }

    destination = {
      net = var.interface_ips.guest
    }
  }
}
