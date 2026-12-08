resource "opnsense_firewall_filter" "dns_to_gateway" {
  enabled     = true
  sequence    = 800
  description = "DNS Network to DNS Gateway"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net = var.interface_ips.dns
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_haproxy" {
  enabled     = true
  sequence    = 810
  description = "DNS Network to HAProxy"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net = "${var.aliases.haproxy},${var.aliases.haproxy_anycast}"
    }
  }
}

moved {
  from = opnsense_firewall_filter.dns_to_kube_internal_dns
  to   = opnsense_firewall_filter.dns_to_kube_platform_dns
}

resource "opnsense_firewall_filter" "dns_to_kube_platform_dns" {
  enabled     = true
  sequence    = 815
  description = "DNS Network to Platform Kubernetes DNS"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      net  = var.aliases.kube_platform_dns
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_internet_ipv4" {
  enabled     = true
  sequence    = 830
  description = "DNS Network to Internet (IPv4)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

resource "opnsense_firewall_filter" "dns_to_internet_ipv6" {
  enabled     = true
  sequence    = 831
  description = "DNS Network to Internet (IPv6)"

  interface = {
    interface = [var.interfaces.dns]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = var.interfaces.dns
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
