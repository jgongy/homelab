resource "opnsense_firewall_filter" "management_to_gateway" {
  enabled     = true
  sequence    = 496
  description = "Management Network to Management Gateway"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      net = var.interface_ips.management
    }
  }
}

resource "opnsense_firewall_filter" "management_to_internet" {
  enabled     = true
  sequence    = 546
  description = "Management Network to Internet"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.management
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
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

resource "opnsense_firewall_filter" "management_dns_to_haproxy" {
  enabled     = true
  sequence    = 2046
  description = "DNS Servers to HAProxy"

  interface = {
    interface = [var.interfaces.management]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.aliases.internal_dns
    }

    destination = {
      net = var.aliases.haproxy
    }
  }
}

resource "opnsense_firewall_filter" "management_dns_to_kube_internal_dns" {
  enabled     = true
  sequence    = 2047
  description = "DNS Servers to Internal Kubernetes DNS"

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
      net = var.aliases.internal_dns
    }

    destination = {
      net  = var.aliases.kube_internal_dns
      port = "53"
    }
  }
}
