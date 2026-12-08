resource "opnsense_firewall_filter" "iot_to_internet_ipv4" {
  enabled     = true
  sequence    = 296
  description = "IoT Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.iot]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.iot
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "iot_to_internet_ipv6" {
  enabled     = true
  sequence    = 297
  description = "IoT Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.iot]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.iot
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}

resource "opnsense_firewall_filter" "iot_to_gateway" {
  enabled     = true
  sequence    = 346
  description = "IoT Network to IoT Gateway"

  interface = {
    interface = [var.interfaces.iot]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.iot
    }

    destination = {
      net = var.interface_ips.iot
    }
  }
}

resource "opnsense_firewall_filter" "iot_airplay_udp_return" {
  enabled     = true
  sequence    = 771
  categories  = [var.categories.casting]
  description = "Airplay Primary/Guest to IoT"

  interface = {
    interface = [var.interfaces.iot]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "UDP"
    log         = true

    source = {
      net  = var.interfaces.iot
      port = "32768-60999"
    }

    destination = {
      net  = "${var.interfaces.guest},${var.interfaces.primary}"
      port = "32768-60999"
    }
  }
}
