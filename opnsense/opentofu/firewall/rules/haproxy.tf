resource "opnsense_firewall_filter" "haproxy_to_gateway" {
  enabled     = true
  sequence    = 850
  description = "HAProxy Network to HAProxy Gateway."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      net = var.interface_ips.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_proxied" {
  enabled     = true
  sequence    = 860
  description = "HAProxy Network to Proxied Services."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.haproxy
    }

    destination = {
      net = "${var.aliases.openbao},${var.aliases.proxmox},${var.aliases.technitium},${var.aliases.certmate}"
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_internet_ipv4" {
  enabled     = true
  sequence    = 880
  description = "HAProxy Network to Internet (IPv4)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "haproxy_to_internet_ipv6" {
  enabled     = true
  sequence    = 881
  description = "HAProxy Network to Internet (IPv6)."

  interface = {
    interface = [var.interfaces.haproxy]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.haproxy
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
