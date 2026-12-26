locals {
  tenancy_ocid        = data.sops_file.oci.data["tenancy_ocid"]
  compartment_ocid    = data.oci_identity_compartments.homelab.compartments[0].id
  availability_domain = data.oci_identity_availability_domains.this.availability_domains[var.availability_domain_index].name
}

data "oci_identity_compartments" "homelab" {
  compartment_id = local.tenancy_ocid
  name           = var.compartment_name
  state          = "ACTIVE"
}

data "oci_identity_availability_domains" "this" {
  compartment_id = local.tenancy_ocid
}

resource "oci_core_vcn" "kube_oci" {
  compartment_id = local.compartment_ocid
  cidr_blocks    = [var.vcn_cidr]
  is_ipv6enabled = true
  display_name   = "kube-oci-vcn"
  dns_label      = "kubeoci"
}

resource "oci_core_internet_gateway" "this" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  enabled        = true
  display_name   = "kube-oci-igw"
}

resource "oci_core_nat_gateway" "this" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "kube-oci-natgw"
}

# Strip OCI's default VCN security list rules (notably TCP/22 from 0.0.0.0/0);
# all packet filtering is enforced explicitly via NSGs.
resource "oci_core_default_security_list" "default" {
  manage_default_resource_id = oci_core_vcn.kube_oci.default_security_list_id
  compartment_id             = local.compartment_ocid
  display_name               = "kube-oci-default-sl-empty"
}

resource "oci_core_security_list" "empty" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "kube-oci-empty-sl"
}

resource "oci_core_route_table" "public" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "kube-oci-public-rt"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv4 egress via Internet Gateway for public NLB subnet."
  }

  route_rules {
    destination       = "::/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv6 egress via Internet Gateway."
  }
}

resource "oci_core_route_table" "workers" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "kube-oci-workers-rt"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_nat_gateway.this.id
    description       = "Default IPv4 egress via NAT Gateway (workers carry no public IPv4)."
  }

  route_rules {
    destination       = "::/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv6 egress/ingress via Internet Gateway."
  }
}

resource "oci_core_subnet" "nlb" {
  compartment_id             = local.compartment_ocid
  vcn_id                     = oci_core_vcn.kube_oci.id
  cidr_block                 = var.nlb_subnet_cidr
  ipv6cidr_block             = cidrsubnet(oci_core_vcn.kube_oci.ipv6cidr_blocks[0], 8, 0)
  display_name               = "kube-oci-nlb"
  dns_label                  = "nlb"
  route_table_id             = oci_core_route_table.public.id
  security_list_ids          = [oci_core_security_list.empty.id]
  prohibit_public_ip_on_vnic = false
  prohibit_internet_ingress  = false
}

resource "oci_core_subnet" "workers" {
  compartment_id             = local.compartment_ocid
  vcn_id                     = oci_core_vcn.kube_oci.id
  cidr_block                 = var.workers_subnet_cidr
  ipv6cidr_block             = cidrsubnet(oci_core_vcn.kube_oci.ipv6cidr_blocks[0], 8, 1)
  display_name               = "kube-oci-workers"
  dns_label                  = "workers"
  route_table_id             = oci_core_route_table.workers.id
  security_list_ids          = [oci_core_security_list.empty.id]
  prohibit_public_ip_on_vnic = false
  prohibit_internet_ingress  = false
}

resource "oci_core_network_security_group" "workers" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "workers-nsg"
}

# Only NLB-forwarded app/game ports (TCP 30080/30443, UDP 30211, and games-nlb-nsg-only TCP 30212)
# are open from outside; all cluster/node management ports (22, 6443, 10250, 50000, 50001) stay closed.
resource "oci_core_network_security_group_security_rule" "workers_intra_ingress" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "all"
  source_type               = "NETWORK_SECURITY_GROUP"
  source                    = oci_core_network_security_group.workers.id
  stateless                 = false
  description               = "Allow all intra-NSG east-west worker traffic (Cilium overlay, kubelet, pod/service traffic)."
}

resource "oci_core_network_security_group_security_rule" "workers_egress_ipv4" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "EGRESS"
  protocol                  = "all"
  destination_type          = "CIDR_BLOCK"
  destination               = "0.0.0.0/0"
  stateless                 = false
  description               = "Stateful IPv4 egress for Tailscale NAT traversal and IPv4-only container registries."
}

resource "oci_core_network_security_group_security_rule" "workers_egress_ipv6" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "EGRESS"
  protocol                  = "all"
  destination_type          = "CIDR_BLOCK"
  destination               = "::/0"
  stateless                 = false
  description               = "Stateful IPv6 egress for Tailscale control/DERP/WireGuard and container registries."
}

resource "oci_core_network_security_group" "apps_nlb" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "apps-nlb-nsg"
}

resource "oci_core_network_security_group" "games_nlb" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "games-nlb-nsg"
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_ingress_ipv4" {
  for_each = toset(["80", "443"])

  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow public IPv4 HTTP/HTTPS traffic to apps-nlb on TCP ${each.value}."

  tcp_options {
    destination_port_range {
      min = tonumber(each.value)
      max = tonumber(each.value)
    }
  }
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_ingress_ipv6" {
  for_each = toset(["80", "443"])

  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow public IPv6 HTTP/HTTPS traffic to apps-nlb on TCP ${each.value}."

  tcp_options {
    destination_port_range {
      min = tonumber(each.value)
      max = tonumber(each.value)
    }
  }
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_egress_workers" {
  for_each = toset([tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)])

  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "EGRESS"
  protocol                  = "6"
  destination_type          = "NETWORK_SECURITY_GROUP"
  destination               = oci_core_network_security_group.workers.id
  stateless                 = false
  description               = "Allow apps-nlb health checks and forwarded TCP ${each.value} traffic to workers."

  tcp_options {
    destination_port_range {
      min = tonumber(each.value)
      max = tonumber(each.value)
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_apps_ipv4" {
  for_each = toset([tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)])

  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow IPv4 TCP ${each.value} to Envoy (required for apps-nlb is_preserve_source)."

  tcp_options {
    destination_port_range {
      min = tonumber(each.value)
      max = tonumber(each.value)
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_apps_ipv6" {
  for_each = toset([tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)])

  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow IPv6 TCP ${each.value} to Envoy (required for apps-nlb is_preserve_source)."

  tcp_options {
    destination_port_range {
      min = tonumber(each.value)
      max = tonumber(each.value)
    }
  }
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_ingress_quic_ipv4" {
  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow public IPv4 HTTP/3 (QUIC) traffic to apps-nlb on UDP 443."

  udp_options {
    destination_port_range {
      min = 443
      max = 443
    }
  }
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_ingress_quic_ipv6" {
  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow public IPv6 HTTP/3 (QUIC) traffic to apps-nlb on UDP 443."

  udp_options {
    destination_port_range {
      min = 443
      max = 443
    }
  }
}

resource "oci_core_network_security_group_security_rule" "apps_nlb_egress_workers_quic" {
  network_security_group_id = oci_core_network_security_group.apps_nlb.id
  direction                 = "EGRESS"
  protocol                  = "17"
  destination_type          = "NETWORK_SECURITY_GROUP"
  destination               = oci_core_network_security_group.workers.id
  stateless                 = false
  description               = "Allow apps-nlb forwarded UDP ${var.apps_https_nodeport} (QUIC) traffic to workers."

  udp_options {
    destination_port_range {
      min = var.apps_https_nodeport
      max = var.apps_https_nodeport
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_apps_quic_ipv4" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow IPv4 UDP ${var.apps_https_nodeport} (QUIC) to Envoy (required for apps-nlb is_preserve_source)."

  udp_options {
    destination_port_range {
      min = var.apps_https_nodeport
      max = var.apps_https_nodeport
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_apps_quic_ipv6" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow IPv6 UDP ${var.apps_https_nodeport} (QUIC) to Envoy (required for apps-nlb is_preserve_source)."

  udp_options {
    destination_port_range {
      min = var.apps_https_nodeport
      max = var.apps_https_nodeport
    }
  }
}

# TODO(ipv4-dual-stack): Palworld UDP ingress/egress and health probe rules; remove IPv4-only game rules once IPv6 is supported.
resource "oci_core_network_security_group_security_rule" "games_nlb_ingress_palworld_ipv4" {
  network_security_group_id = oci_core_network_security_group.games_nlb.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow public IPv4 Palworld UDP traffic on port ${var.palworld_public_port}."

  udp_options {
    destination_port_range {
      min = var.palworld_public_port
      max = var.palworld_public_port
    }
  }
}

resource "oci_core_network_security_group_security_rule" "games_nlb_egress_palworld_workers" {
  network_security_group_id = oci_core_network_security_group.games_nlb.id
  direction                 = "EGRESS"
  protocol                  = "17"
  destination_type          = "NETWORK_SECURITY_GROUP"
  destination               = oci_core_network_security_group.workers.id
  stateless                 = false
  description               = "Allow games-nlb forwarded Palworld UDP traffic to worker NodePort ${var.palworld_nodeport_udp}."

  udp_options {
    destination_port_range {
      min = var.palworld_nodeport_udp
      max = var.palworld_nodeport_udp
    }
  }
}

resource "oci_core_network_security_group_security_rule" "games_nlb_egress_palworld_health" {
  network_security_group_id = oci_core_network_security_group.games_nlb.id
  direction                 = "EGRESS"
  protocol                  = "6"
  destination_type          = "NETWORK_SECURITY_GROUP"
  destination               = oci_core_network_security_group.workers.id
  stateless                 = false
  description               = "Allow games-nlb TCP health probes to worker NodePort ${var.palworld_health_nodeport_tcp}."

  tcp_options {
    destination_port_range {
      min = var.palworld_health_nodeport_tcp
      max = var.palworld_health_nodeport_tcp
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_palworld_udp_ipv4" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "0.0.0.0/0"
  stateless                 = false
  description               = "Allow IPv4 UDP ${var.palworld_nodeport_udp} to Palworld NodePort (required for games-nlb is_preserve_source)."

  udp_options {
    destination_port_range {
      min = var.palworld_nodeport_udp
      max = var.palworld_nodeport_udp
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_palworld_health_nlb" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source_type               = "NETWORK_SECURITY_GROUP"
  source                    = oci_core_network_security_group.games_nlb.id
  stateless                 = false
  description               = "Allow games-nlb internal TCP health probes ONLY on NodePort ${var.palworld_health_nodeport_tcp}."

  tcp_options {
    destination_port_range {
      min = var.palworld_health_nodeport_tcp
      max = var.palworld_health_nodeport_tcp
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_wireguard_ipv6" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow IPv6 WireGuard UDP 51821 for OPNsense wg-admin site-to-site tunnel."

  udp_options {
    destination_port_range {
      min = 51821
      max = 51821
    }
  }
}

resource "oci_core_network_security_group_security_rule" "workers_ingress_tailscale_ipv6" {
  network_security_group_id = oci_core_network_security_group.workers.id
  direction                 = "INGRESS"
  protocol                  = "17"
  source_type               = "CIDR_BLOCK"
  source                    = "::/0"
  stateless                 = false
  description               = "Allow IPv6 Tailscale WireGuard UDP 41641 for direct P2P tunnels with home proxies."

  udp_options {
    destination_port_range {
      min = 41641
      max = 41641
    }
  }
}
