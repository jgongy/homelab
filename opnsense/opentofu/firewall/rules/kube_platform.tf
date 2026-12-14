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

moved {
  from = opnsense_firewall_filter.kube_platform_to_gateway
  to   = opnsense_firewall_filter.kube_platform_to_gateway_icmp6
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

resource "opnsense_firewall_filter" "kube_platform_block_gateway_self" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 305
  description = "${each.value.label} Block Own Gateway"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "block"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      net = each.value.gateway_ip
    }
  }
}

resource "opnsense_firewall_filter" "kube_platform_block_peer_gateway" {
  for_each = local.kube_platform_interfaces

  enabled     = true
  sequence    = 306
  description = "${each.value.label} Block ${each.value.peer_label} Gateway"

  interface = {
    interface = [each.value.iface]
  }

  filter = {
    action      = "block"
    direction   = "in"
    quick       = true
    ip_protocol = "inet46"
    protocol    = "any"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      net = each.value.peer_gateway_ip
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
      net    = var.aliases.internal_ipv6_local
    }
  }
}
