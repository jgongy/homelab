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
