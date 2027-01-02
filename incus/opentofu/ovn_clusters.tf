locals {
  # On-prem workload Kubernetes clusters hosted on compute Incus OVN.
  # Each cluster gets its own restricted Incus project, OVN VPC, and a minimal
  # hypervisor-enforced air-gap ACL for internal worker NICs; all east-west and
  # service authorization stays at L7 (Envoy, Istio Ambient ztunnel, OpenBao JWT, Cilium).
  ovn_workload_clusters = {
    "kube-home" = {
      project     = incus_project.kube_home.name
      vpc_cidr_v6 = "fd0d:5283:9200:8900::1/64"
    }
  }
}

resource "incus_network" "workload_cluster" {
  for_each = local.ovn_workload_clusters

  depends_on = [
    incus_network.uplink_vlan88,
  ]

  remote      = "compute"
  project     = each.value.project
  name        = each.key
  type        = "ovn"
  description = "Workload Kubernetes cluster OVN VPC for ${each.key}."

  config = {
    "ipv4.address" = "none"
    "ipv6.address" = each.value.vpc_cidr_v6
    "ipv6.dhcp"    = "false"
    "ipv6.nat"     = "false"
    "network"      = incus_network.uplink_vlan88["compute"].name
  }
}

resource "incus_network_acl" "workload_cluster_airgap" {
  for_each = local.ovn_workload_clusters

  remote      = "compute"
  project     = each.value.project
  name        = "${each.key}-airgap"
  description = "Minimal hypervisor-enforced internet air-gap ACL for ${each.key} internal worker NICs."

  ingress = [
    {
      action      = "allow"
      state       = "enabled"
      description = "Defer ingress filtering and service authorization to VyOS, Cilium, Envoy, and Istio Ambient."
    },
  ]

  egress = [
    {
      action      = "drop"
      state       = "enabled"
      description = "Block direct global IPv6 and NAT64 internet egress even if a guest spoofs another IP."
      destination = "2000::/3,64:ff9b::/96"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow internal ULA egress; VyOS, Cilium, Envoy, and Istio Ambient enforce east-west policy."
      destination = "fd0d:5283:9200::/48"
    },
  ]
}
