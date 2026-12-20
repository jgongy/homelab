locals {
  kube_platform_interfaces = {
    control_plane = {
      iface           = var.interfaces.kube_platform_control_plane
      gateway_ip      = var.interface_ips.kube_platform_control_plane
      peer_iface      = var.interfaces.kube_platform_worker
      peer_gateway_ip = var.interface_ips.kube_platform_worker
      label           = "Platform Kubernetes Control Plane"
      peer_label      = "Platform Kubernetes Workers"
    }
    worker = {
      iface           = var.interfaces.kube_platform_worker
      gateway_ip      = var.interface_ips.kube_platform_worker
      peer_iface      = var.interfaces.kube_platform_control_plane
      peer_gateway_ip = var.interface_ips.kube_platform_control_plane
      label           = "Platform Kubernetes Workers"
      peer_label      = "Platform Kubernetes Control Plane"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_gateway_icmp6" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 300
  description = "${each.value.label} to Gateway (ICMPv6)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net = each.value.gateway_ip
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_gateway_ntp" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 301
  description = "${each.value.label} to Gateway (NTP)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = each.value.gateway_ip
      port = "123"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_worker_to_gateway_bgp" {
  enabled     = true
  sequence    = 302
  description = "Platform Kubernetes Workers to Gateway (BGP)"

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_bgp_speakers
    }

    destination = {
      net  = var.interface_ips.kube_platform_worker
      port = "179"
    }
  }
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
    ip_protocol = "inet6"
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
    ip_protocol = "inet6"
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
    ip_protocol = "inet6"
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
    ip_protocol = "inet6"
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
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      net  = var.aliases.haproxy_anycast
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_hcp_to_oci_metrics" {
  enabled     = true
  sequence    = 340
  description = "Platform Kubernetes HCP Nodes to Internal OCI Metrics Receiver."

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_hcp
    }

    destination = {
      net  = var.aliases.kube_internal_oci_metrics
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_workers_to_dmz_zot" {
  enabled     = true
  sequence    = 341
  description = "Platform Kubernetes Worker Nodes to DMZ Zot Registry."

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_workers
    }

    destination = {
      net  = var.aliases.kube_dmz_zot
      port = "443"
    }
  }
}

# TODO(security): Revisit hosting OCI-facing Tailscale proxies on kube-platform versus a lower-trust boundary.
resource "opnsense_firewall_filter" "kube_platform_hcp_to_dmz_zot" {
  enabled     = true
  sequence    = 342
  description = "Platform Kubernetes HCP Nodes to DMZ Zot Registry."

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_hcp
    }

    destination = {
      net  = var.aliases.kube_dmz_zot
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_workers_to_dmz_webhooks" {
  enabled     = true
  sequence    = 343
  description = "Platform Kubernetes Worker Nodes to DMZ Webhook Proxy."

  interface = {
    interface = [var.interfaces.kube_platform_worker]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP"
    log         = false

    source = {
      net = var.aliases.kube_platform_workers
    }

    destination = {
      net  = var.aliases.kube_dmz_webhooks
      port = "443"
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_ipv6" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 346
  description = "${each.value.label} to Internet (IPv6 TCP/UDP)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "TCP/UDP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
      port   = var.aliases.ports_non_dns
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_to_internet_icmp6" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 346
  description = "${each.value.label} to Internet (ICMPv6)"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "IPV6-ICMP"
    log         = false

    source = {
      net = each.value.iface
    }

    destination = {
      invert = true
      net    = var.aliases.internal_ipv6_local
    }
  }
}
