locals {
  apps_nlb_specs = {
    for pair in flatten([
      for proto_key, ports in {
        http  = { listener = 80, backend = var.apps_http_nodeport, protocol = "TCP" }
        https = { listener = 443, backend = var.apps_https_nodeport, protocol = "TCP_AND_UDP" }
        } : [
        for fam_key, ip_ver in { v4 = "IPV4", v6 = "IPV6" } : {
          key                       = "${proto_key}-${fam_key}"
          name                      = "apps-${proto_key}-${fam_key}"
          port                      = ports.listener
          backend_port              = ports.backend
          protocol                  = ports.protocol
          ip_version                = ip_ver
          fam_key                   = fam_key
        }
      ]
    ]) : pair.key => pair
  }

  apps_nlb_backends = {
    for pair in flatten([
      for spec_key, spec in local.apps_nlb_specs : [
        for worker_key, _ in local.workers : {
          key        = "${spec_key}-${worker_key}"
          spec_key   = spec_key
          fam_key    = spec.fam_key
          worker_key = worker_key
          port       = spec.backend_port
        }
      ]
    ]) : pair.key => pair
  }

  nlb_public_ips = {
    apps  = "kube-oci-apps-nlb-ipv4"
    games = "kube-oci-games-nlb-ipv4"
  }

  apps_nlb_public_ipv4  = oci_core_public_ip.nlb["apps"].ip_address
  apps_nlb_public_ipv6  = [for ip in oci_network_load_balancer_network_load_balancer.apps.ip_addresses : ip.ip_address if ip.ip_version == "IPV6"][0]
  games_nlb_public_ipv4 = oci_core_public_ip.nlb["games"].ip_address
  games_nlb_public_ipv6 = [for ip in oci_network_load_balancer_network_load_balancer.games.ip_addresses : ip.ip_address if ip.ip_version == "IPV6"][0]
}

moved {
  from = oci_core_public_ip.apps_nlb
  to   = oci_core_public_ip.nlb["apps"]
}

moved {
  from = oci_core_public_ip.games_nlb
  to   = oci_core_public_ip.nlb["games"]
}

resource "oci_core_public_ip" "nlb" {
  for_each = local.nlb_public_ips

  compartment_id = local.compartment_ocid
  display_name   = each.value
  lifetime       = "RESERVED"

  lifecycle {
    # OCI attaches the NLB's internal private_ip_id server-side via reserved_ips.
    ignore_changes = [private_ip_id]
  }
}

resource "oci_network_load_balancer_network_load_balancer" "apps" {
  compartment_id             = local.compartment_ocid
  display_name               = "kube-oci-apps-nlb"
  nlb_ip_version             = "IPV4_AND_IPV6"
  subnet_id                  = oci_core_subnet.nlb.id
  network_security_group_ids = [oci_core_network_security_group.apps_nlb.id]

  reserved_ips {
    id = oci_core_public_ip.nlb["apps"].id
  }
}

resource "oci_network_load_balancer_backend_set" "apps" {
  for_each = local.apps_nlb_specs

  name                     = each.value.name
  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.apps.id
  ip_version               = each.value.ip_version
  is_preserve_source       = true
  policy                   = "FIVE_TUPLE"

  health_checker {
    protocol = "TCP"
    port     = each.value.backend_port
  }
}

resource "oci_network_load_balancer_backend" "apps" {
  for_each = local.apps_nlb_backends

  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.apps.id
  backend_set_name         = oci_network_load_balancer_backend_set.apps[each.value.spec_key].name
  ip_address               = each.value.fam_key == "v4" ? oci_core_instance.workers[each.value.worker_key].private_ip : data.oci_core_ipv6s.workers[each.value.worker_key].ipv6s[0].ip_address
  port                     = each.value.port
  name                     = "apps-${each.key}"
}

resource "oci_network_load_balancer_listener" "apps" {
  for_each = local.apps_nlb_specs

  name                     = each.value.name
  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.apps.id
  default_backend_set_name = oci_network_load_balancer_backend_set.apps[each.key].name
  ip_version               = each.value.ip_version
  protocol                 = each.value.protocol
  port                     = each.value.port
}

resource "oci_network_load_balancer_network_load_balancer" "games" {
  compartment_id             = local.compartment_ocid
  display_name               = "kube-oci-games-nlb"
  nlb_ip_version             = "IPV4_AND_IPV6"
  subnet_id                  = oci_core_subnet.nlb.id
  network_security_group_ids = [oci_core_network_security_group.games_nlb.id]

  reserved_ips {
    id = oci_core_public_ip.nlb["games"].id
  }
}

# TODO: Palworld UDP backend set, backend, and listener; remove IPv4-only resources once IPv6 is supported.
resource "oci_network_load_balancer_backend_set" "palworld_udp_v4" {
  name                     = "palworld-udp-v4"
  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.games.id
  ip_version               = "IPV4"
  is_preserve_source       = true
  is_fail_open             = false # Fail closed if all backends are unhealthy.
  policy                   = "FIVE_TUPLE"

  health_checker {
    protocol = "TCP"
    port     = var.palworld_health_nodeport_tcp
  }
}

resource "oci_network_load_balancer_backend" "palworld_udp_v4_worker_00" {
  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.games.id
  backend_set_name         = oci_network_load_balancer_backend_set.palworld_udp_v4.name
  ip_address               = oci_core_instance.workers["00"].private_ip
  port                     = var.palworld_nodeport_udp
  name                     = "palworld-udp-v4-00"
}

resource "oci_network_load_balancer_listener" "palworld_udp_v4" {
  name                     = "palworld-udp-v4"
  network_load_balancer_id = oci_network_load_balancer_network_load_balancer.games.id
  default_backend_set_name = oci_network_load_balancer_backend_set.palworld_udp_v4.name
  ip_version               = "IPV4"
  protocol                 = "UDP"
  port                     = var.palworld_public_port
}
