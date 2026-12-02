locals {
  kube_internal_interfaces = {
    control_plane = {
      iface      = var.interfaces.kube_control_plane_internal
      gateway_ip = var.interface_ips.kube_control_plane_internal
      peer_iface = var.interfaces.kube_worker_plane_internal
      label      = "Internal Kubernetes Control Plane"
      peer_label = "Internal Kubernetes Workers"
    }
    worker = {
      iface      = var.interfaces.kube_worker_plane_internal
      gateway_ip = var.interface_ips.kube_worker_plane_internal
      peer_iface = var.interfaces.kube_control_plane_internal
      label      = "Internal Kubernetes Workers"
      peer_label = "Internal Kubernetes Control Plane"
    }
  }
}

resource "opnsense_firewall_filter" "kube_internal_to_gateway" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_peer_tier" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_omni_https" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_omni_machine_api" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_omni_siderolink" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_haproxy_https" {
  for_each = local.kube_internal_interfaces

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
    ip_protocol = "inet"
    protocol    = "TCP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = var.aliases.haproxy
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_internal_workers_to_technitium_notify" {
  enabled     = true
  sequence    = 337
  description = "Internal Kubernetes Workers to Technitium DNS NOTIFY"

  interface = {
    interface = [var.interfaces.kube_worker_plane_internal]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = var.interfaces.kube_worker_plane_internal
    }

    destination = {
      net  = var.aliases.technitium
      port = "53"
    }
  }
}

resource "opnsense_firewall_filter" "kube_internal_to_internet_ipv4" {
  for_each = local.kube_internal_interfaces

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

resource "opnsense_firewall_filter" "kube_internal_to_internet_ipv6" {
  for_each = local.kube_internal_interfaces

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
