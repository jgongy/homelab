data "sops_file" "ovn_ic" {
  source_file = "${path.module}/../secrets/ovn-ic.sops.yaml"
}

locals {
  ovn_clusters = {
    control = {
      members = ["beelink-eq14-00", "beelink-eq14-01"]
      uplink_config = {
        "bgp.peers.vyos.address" = "fd0d:5283:9200:1000::1"
        "bgp.peers.vyos.asn"     = "64864"
        "dns.nameservers"        = "fd0d:5283:9200:53::53"
        "ipv4.gateway"           = "10.0.88.1/24"
        "ipv4.ovn.ranges"        = "10.0.88.60-10.0.88.90"
        "ipv6.gateway"           = "fd0d:5283:9200:8800::1/64"
        "ipv6.ovn.ranges"        = "fd0d:5283:9200:8800::60-fd0d:5283:9200:8800::90"
        "ipv6.routes"            = "fd0d:5283:9200:a000::/64,fd0d:5283:9200:ca20::/63"
        "ovn.ingress_mode"       = "routed"
        "vlan"                   = "88"
      }
      vpc_cidr_v6 = "fd0d:5283:9200:a000::1/64"
    }
    compute = {
      members = ["hp-prodesk-600-00", "hp-prodesk-600-01", "hp-prodesk-600-02"]
      uplink_config = {
        "bgp.peers.vyos.address" = "fd0d:5283:9200:1000::1"
        "bgp.peers.vyos.asn"     = "64864"
        "dns.nameservers"        = "fd0d:5283:9200:53::53"
        "ipv4.gateway"           = "10.0.88.1/24"
        "ipv4.ovn.ranges"        = "10.0.88.10-10.0.88.50"
        "ipv6.gateway"           = "fd0d:5283:9200:8800::1/64"
        "ipv6.ovn.ranges"        = "fd0d:5283:9200:8800::10-fd0d:5283:9200:8800::50"
        "ipv6.routes"            = "fd0d:5283:9200:a100::/64,fd0d:5283:9200:80::/64,fd0d:5283:9200:ca00::/60,fd0d:5283:9200:ca10::/64,fd0d:5283:9200:8900::/56"
        "ovn.ingress_mode"       = "routed"
        "vlan"                   = "88"
      }
      vpc_cidr_v6 = "fd0d:5283:9200:a100::1/64"
    }
  }

  ovn_member_uplinks = merge([
    for cluster, cfg in local.ovn_clusters : {
      for member in cfg.members : "${cluster}:${member}" => {
        remote = cluster
        target = member
      }
    }
  ]...)

  ovn_ic_nb_endpoints = "ssl:[fd0d:5283:9200:8800::201]:6645,ssl:[fd0d:5283:9200:8800::202]:6645,ssl:[fd0d:5283:9200:8800::203]:6645"
  ovn_ic_sb_endpoints = "ssl:[fd0d:5283:9200:8800::201]:6646,ssl:[fd0d:5283:9200:8800::202]:6646,ssl:[fd0d:5283:9200:8800::203]:6646"
}

resource "incus_network" "uplink_vlan88_node" {
  for_each = local.ovn_member_uplinks

  remote = each.value.remote
  target = each.value.target
  name   = "uplink-vlan88"
  type   = "physical"

  config = {
    "parent" = "lan0"
  }
}

resource "incus_network" "uplink_vlan88" {
  for_each = local.ovn_clusters

  depends_on = [incus_network.uplink_vlan88_node]

  remote      = each.key
  name        = "uplink-vlan88"
  type        = "physical"
  description = "Shared SDN transit uplink on VLAN 88."
  config      = each.value.uplink_config
}

resource "incus_network_integration" "homelab_ic" {
  for_each = local.ovn_clusters

  remote      = each.key
  name        = "homelab-ic"
  type        = "ovn"
  description = "Shared multi-AZ OVN Interconnect databases on VLAN 88."

  config = {
    "ovn.northbound_connection" = local.ovn_ic_nb_endpoints
    "ovn.southbound_connection" = local.ovn_ic_sb_endpoints
    "ovn.ca_cert"               = data.sops_file.ovn_ic.data["ca_cert"]
    "ovn.client_cert"           = data.sops_file.ovn_ic.data["client_cert"]
    "ovn.client_key"            = data.sops_file.ovn_ic.data["client_key"]
    "ovn.transit.pattern"       = "ts-incus-{{ integrationName }}-{{ peerName }}"
  }
}
