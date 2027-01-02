locals {
  # Admin and Kubernetes/Talos networks allowed to reach infrastructure services.
  infra_admin_cidrs       = "fd0d:5283:9200:2000::/64,fd0d:5283:9200:3000::/64,fd0d:5283:9200:1000::250/128,fd0d:5283:9200:1000::251/128"
  infra_k8s_cidrs         = "fd0d:5283:9200:ca00::/56,fd0d:5283:9200:3001::/64"
  infra_omni_client_cidrs = "fd0d:5283:9200:8900::/56"
  infra_ovn_cidrs         = "fd0d:5283:9200:a000::/64,fd0d:5283:9200:a100::/64,fd0d:5283:9200:80::10/128,fd0d:5283:9200:80::11/128"
  infra_hypervisors       = "fd0d:5283:9200:1000::201/128,fd0d:5283:9200:1000::202/128,fd0d:5283:9200:1000::203/128,fd0d:5283:9200:1000::204/128,fd0d:5283:9200:1000::205/128,fd0d:5283:9200:1000::254/128"
  infra_dns_peers         = "fd0d:5283:9200:5300::5/128,fd0d:5283:9200:5300::6/128"
  nat64_non_global        = "64:ff9b::/104,64:ff9b::a00:0/104,64:ff9b::6440:0/106,64:ff9b::7f00:0/104,64:ff9b::a9fe:0/112,64:ff9b::ac10:0/108,64:ff9b::c0a8:0/112,64:ff9b::e000:0/100,64:ff9b::f000:0/100"
}

resource "incus_network_acl" "infrastructure" {
  for_each = local.ovn_clusters

  remote      = each.key
  name        = "infrastructure"
  description = "Least-privilege security ACL for infrastructure OVN VPCs."

  ingress = [
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow intra-VPC and cross-AZ OVN IC traffic across infrastructure networks and OpenBao VIPs."
      source      = local.infra_ovn_cidrs
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow admin and Primary LAN SSH access."
      source           = local.infra_admin_cidrs
      protocol         = "tcp"
      destination_port = "22"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow admin, Primary LAN, and Kubernetes HTTPS access."
      source           = "${local.infra_admin_cidrs},${local.infra_k8s_cidrs}"
      protocol         = "tcp"
      destination_port = "443,8200,8202"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow Technitium DNS nodes to pull mTLS certificates from OpenBao."
      source           = local.infra_dns_peers
      protocol         = "tcp"
      destination_port = "443,8200,8202"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow workload clusters to reach Omni HTTPS endpoint without exposing OpenBao or CertMate."
      source           = local.infra_omni_client_cidrs
      destination      = "fd0d:5283:9200:a000::80/128"
      protocol         = "tcp"
      destination_port = "443"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow Primary LAN and Kubernetes/Talos nodes to reach Omni API, Machine API, discovery, and Kubernetes proxy ports."
      source           = "${local.infra_admin_cidrs},${local.infra_k8s_cidrs},${local.infra_omni_client_cidrs}"
      protocol         = "tcp"
      destination_port = "8090,8091,8092,8093,8100"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow Primary LAN and Kubernetes/Talos nodes to reach Omni SideroLink WireGuard."
      source           = "${local.infra_admin_cidrs},${local.infra_k8s_cidrs},${local.infra_omni_client_cidrs}"
      protocol         = "udp"
      destination_port = "50180"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow ICMPv6 from internal ULA prefixes."
      source      = "fd0d:5283:9200::/48"
      protocol    = "icmp6"
    },
  ]

  egress = [
    {
      action           = "drop"
      state            = "enabled"
      description      = "Block direct port 53 TCP egress to internet or NAT64."
      destination      = "64:ff9b::/96,2000::/3"
      protocol         = "tcp"
      destination_port = "53"
    },
    {
      action           = "drop"
      state            = "enabled"
      description      = "Block direct port 53 UDP egress to internet or NAT64."
      destination      = "64:ff9b::/96,2000::/3"
      protocol         = "udp"
      destination_port = "53"
    },
    {
      action      = "drop"
      state       = "enabled"
      description = "Block NAT64 access to non-global IPv4 ranges."
      destination = local.nat64_non_global
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow intra-VPC and cross-AZ OVN IC traffic across infrastructure networks and OpenBao VIPs."
      destination = local.infra_ovn_cidrs
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow DNS TCP queries to Anycast VIP."
      destination      = "fd0d:5283:9200:53::53/128"
      protocol         = "tcp"
      destination_port = "53"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow DNS UDP queries to Anycast VIP."
      destination      = "fd0d:5283:9200:53::53/128"
      protocol         = "udp"
      destination_port = "53"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow Omni and infrastructure hosts to reach Incus cluster APIs and Operations Center."
      destination      = local.infra_hypervisors
      protocol         = "tcp"
      destination_port = "8443"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow egress to Talos and Kubernetes subnets."
      destination = "${local.infra_k8s_cidrs},${local.infra_omni_client_cidrs}"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow ICMPv6 within internal ULA prefix and for internet PMTUD."
      destination = "fd0d:5283:9200::/48,64:ff9b::/96,2000::/3"
      protocol    = "icmp6"
    },
    {
      action           = "allow"
      state            = "enabled"
      description      = "Allow NTP over NAT64 and global IPv6."
      destination      = "64:ff9b::/96,2000::/3"
      protocol         = "udp"
      destination_port = "123"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow global IPv6 and NAT64 outbound TCP internet access."
      destination = "64:ff9b::/96,2000::/3"
      protocol    = "tcp"
    },
    {
      action      = "allow"
      state       = "enabled"
      description = "Allow global IPv6 and NAT64 outbound UDP internet access."
      destination = "64:ff9b::/96,2000::/3"
      protocol    = "udp"
    },
  ]
}

resource "incus_network" "infrastructure" {
  for_each = local.ovn_clusters

  depends_on = [
    incus_network.uplink_vlan88,
    incus_network_acl.infrastructure,
  ]

  remote      = each.key
  name        = "infrastructure"
  type        = "ovn"
  description = "Infrastructure OVN VPC on ${each.key}."

  config = {
    "ipv4.address"                         = "none"
    "ipv6.address"                         = each.value.vpc_cidr_v6
    "ipv6.dhcp"                            = "false"
    "ipv6.nat"                             = "false"
    "network"                              = incus_network.uplink_vlan88[each.key].name
    "security.acls"                        = incus_network_acl.infrastructure[each.key].name
    "security.acls.default.egress.action"  = "drop"
    "security.acls.default.ingress.action" = "drop"
  }
}

resource "incus_network_peer" "infrastructure_ic" {
  for_each = local.ovn_clusters

  remote             = each.key
  network            = incus_network.infrastructure[each.key].name
  name               = "infrastructure"
  type               = "remote"
  target_integration = incus_network_integration.homelab_ic[each.key].name
  description        = "Mutual cross-AZ OVN Interconnect peering for infrastructure."
}
