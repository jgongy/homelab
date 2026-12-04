locals {
  kube_platform_interfaces = {
    control_plane = {
      iface      = var.interfaces.kube_platform_control_plane
      gateway_ip = var.interface_ips.kube_platform_control_plane
      peer_iface = var.interfaces.kube_platform_worker
      label      = "Platform Kubernetes Control Plane"
      peer_label = "Platform Kubernetes Workers"
    }
    worker = {
      iface      = var.interfaces.kube_platform_worker
      gateway_ip = var.interface_ips.kube_platform_worker
      peer_iface = var.interfaces.kube_platform_control_plane
      label      = "Platform Kubernetes Workers"
      peer_label = "Platform Kubernetes Control Plane"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_gateway
  to   = opnsense_firewall_filter.kube_platform_to_gateway
}

resource "opnsense_firewall_filter" "kube_platform_to_gateway" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 300
  description = "${each.value.label} to Gateway"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net = each.value.gateway_ip
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_peer_tier
  to   = opnsense_firewall_filter.kube_platform_node_peering
}

resource "opnsense_firewall_filter" "kube_platform_node_peering" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 310
  description = "${each.value.label} to ${each.value.peer_label}"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net = each.value.peer_iface
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_omni_https
  to   = opnsense_firewall_filter.kube_platform_to_omni_https
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_https" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 320
  description = "${each.value.label} to Omni HTTPS"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = var.aliases.omni
      port = "443"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_omni_machine_api
  to   = opnsense_firewall_filter.kube_platform_to_omni_machine_api
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_machine_api" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 325
  description = "${each.value.label} to Omni Machine API"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = var.aliases.omni
      port = "8090-8093"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_omni_siderolink
  to   = opnsense_firewall_filter.kube_platform_to_omni_siderolink
}

resource "opnsense_firewall_filter" "kube_platform_to_omni_siderolink" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 330
  description = "${each.value.label} to Omni SideroLink WireGuard"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "UDP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = var.aliases.omni
      port = "50180"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_haproxy_https
  to   = opnsense_firewall_filter.kube_platform_to_haproxy_https
}

resource "opnsense_firewall_filter" "kube_platform_to_haproxy_https" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 335
  description = "${each.value.label} to HAProxy HTTPS"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = "${var.aliases.haproxy},${var.aliases.haproxy_anycast}"
      port = "443"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_workers_to_technitium_notify
  to   = opnsense_firewall_filter.kube_platform_workers_to_technitium_notify
}

resource "opnsense_firewall_filter" "kube_platform_workers_to_technitium_notify" {
  enabled     = true
  sequence    = 337
  description = "Platform Kubernetes Workers to Technitium DNS NOTIFY"

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.kube_platform_worker
    }

    destination = {
      net  = var.aliases.technitium
      port = "53"
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_internet_ipv4
  to   = opnsense_firewall_filter.kube_platform_to_internet_ipv4
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_ipv4" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 345
  description = "${each.value.label} to Internet (IPv4)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "any"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      invert = true
      net    = var.aliases.rfc_1918
    }
  }
}

moved {
  from = opnsense_firewall_filter.kube_internal_to_internet_ipv6
  to   = opnsense_firewall_filter.kube_platform_to_internet_ipv6
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_ipv6" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 346
  description = "${each.value.label} to Internet (IPv6)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "any"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      invert = true
      net    = var.aliases.ipv6_ula
    }
  }
}
