locals {
  kube_platform_ovn = {
    control = {
      project     = incus_project.kube_platform_control.name
      vpc_cidr_v6 = "fd0d:5283:9200:ca20::1/64"
    }
    compute = {
      project     = incus_project.kube_platform.name
      vpc_cidr_v6 = "fd0d:5283:9200:ca10::1/64"
    }
  }

  kube_platform_api_backends = {
    "cp-00" = "fd0d:5283:9200:ca20::11"
  }
}

resource "incus_network" "kube_platform" {
  for_each = local.kube_platform_ovn

  depends_on = [
    incus_network.uplink_vlan88,
  ]

  remote      = each.key
  project     = each.value.project
  name        = "kube-platform"
  type        = "ovn"
  description = "Platform Kubernetes OVN VPC on ${each.key}."

  config = {
    "ipv4.address"       = "none"
    "ipv6.address"       = each.value.vpc_cidr_v6
    "ipv6.dhcp"          = "true"
    "ipv6.dhcp.stateful" = "true"
    "ipv6.nat"           = "false"
    "network"            = incus_network.uplink_vlan88[each.key].name
  }
}

resource "incus_network_peer" "kube_platform_ic" {
  for_each = local.kube_platform_ovn

  remote             = each.key
  project            = each.value.project
  network            = incus_network.kube_platform[each.key].name
  name               = "kube-platform"
  type               = "remote"
  target_integration = incus_network_integration.homelab_ic[each.key].name
  description        = "Mutual cross-AZ OVN Interconnect peering for kube-platform."
}

resource "incus_network_lb" "kube_platform_api" {
  remote         = "control"
  project        = incus_project.kube_platform_control.name
  network        = incus_network.kube_platform["control"].name
  listen_address = "fd0d:5283:9200:ca21::10"
  description    = "kube-platform Kubernetes API load balancer VIP."

  dynamic "backend" {
    for_each = local.kube_platform_api_backends

    content {
      name           = backend.key
      target_address = backend.value
      target_port    = "6443"
    }
  }

  port {
    listen_port    = "6443"
    protocol       = "tcp"
    target_backend = keys(local.kube_platform_api_backends)
  }
}
