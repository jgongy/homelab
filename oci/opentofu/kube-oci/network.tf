locals {
  tenancy_ocid        = data.sops_file.oci.data["tenancy_ocid"]
  compartment_ocid    = data.oci_identity_compartments.homelab.compartments[0].id
  availability_domain = data.oci_identity_availability_domains.this.availability_domains[var.availability_domain_index].name

  # Only NLB-forwarded app/game ports (TCP 30080/30443, UDP 30211, and games-nlb-nsg-only TCP 30212)
  # are open from outside; all cluster/node management ports (22, 6443, 10250, 50000, 50001) stay closed.
  nsg_rules = merge(
    {
      workers_intra_ingress = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "all"
        source_type = "NETWORK_SECURITY_GROUP"
        source      = oci_core_network_security_group.workers.id
        description = "Allow all intra-NSG east-west worker traffic (Cilium overlay, kubelet, pod/service traffic)."
      }
      workers_egress_ipv4 = {
        nsg              = oci_core_network_security_group.workers.id
        direction        = "EGRESS"
        protocol         = "all"
        destination_type = "CIDR_BLOCK"
        destination      = "0.0.0.0/0"
        description      = "Stateful IPv4 egress for Tailscale NAT traversal and IPv4-only container registries."
      }
      workers_egress_ipv6 = {
        nsg              = oci_core_network_security_group.workers.id
        direction        = "EGRESS"
        protocol         = "all"
        destination_type = "CIDR_BLOCK"
        destination      = "::/0"
        description      = "Stateful IPv6 egress for Tailscale control/DERP/WireGuard and container registries."
      }
      apps_nlb_ingress_quic_ipv4 = {
        nsg         = oci_core_network_security_group.apps_nlb.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        udp_port    = 443
        description = "Allow public IPv4 HTTP/3 (QUIC) traffic to apps-nlb on UDP 443."
      }
      apps_nlb_ingress_quic_ipv6 = {
        nsg         = oci_core_network_security_group.apps_nlb.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        udp_port    = 443
        description = "Allow public IPv6 HTTP/3 (QUIC) traffic to apps-nlb on UDP 443."
      }
      apps_nlb_egress_workers_quic = {
        nsg              = oci_core_network_security_group.apps_nlb.id
        direction        = "EGRESS"
        protocol         = "17"
        destination_type = "NETWORK_SECURITY_GROUP"
        destination      = oci_core_network_security_group.workers.id
        udp_port         = var.apps_https_nodeport
        description      = "Allow apps-nlb forwarded UDP ${var.apps_https_nodeport} (QUIC) traffic to workers."
      }
      workers_ingress_apps_quic_ipv4 = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        udp_port    = var.apps_https_nodeport
        description = "Allow IPv4 UDP ${var.apps_https_nodeport} (QUIC) to Envoy (required for apps-nlb is_preserve_source)."
      }
      workers_ingress_apps_quic_ipv6 = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        udp_port    = var.apps_https_nodeport
        description = "Allow IPv6 UDP ${var.apps_https_nodeport} (QUIC) to Envoy (required for apps-nlb is_preserve_source)."
      }
      # TODO: Palworld UDP ingress/egress and health probe rules; remove IPv4-only game rules once IPv6 is supported.
      games_nlb_ingress_palworld_ipv4 = {
        nsg         = oci_core_network_security_group.games_nlb.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        udp_port    = var.palworld_public_port
        description = "Allow public IPv4 Palworld UDP traffic on port ${var.palworld_public_port}."
      }
      games_nlb_egress_palworld_workers = {
        nsg              = oci_core_network_security_group.games_nlb.id
        direction        = "EGRESS"
        protocol         = "17"
        destination_type = "NETWORK_SECURITY_GROUP"
        destination      = oci_core_network_security_group.workers.id
        udp_port         = var.palworld_nodeport_udp
        description      = "Allow games-nlb forwarded Palworld UDP traffic to worker NodePort ${var.palworld_nodeport_udp}."
      }
      games_nlb_egress_palworld_health = {
        nsg              = oci_core_network_security_group.games_nlb.id
        direction        = "EGRESS"
        protocol         = "6"
        destination_type = "NETWORK_SECURITY_GROUP"
        destination      = oci_core_network_security_group.workers.id
        tcp_port         = var.palworld_health_nodeport_tcp
        description      = "Allow games-nlb TCP health probes to worker NodePort ${var.palworld_health_nodeport_tcp}."
      }
      workers_ingress_palworld_udp_ipv4 = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        udp_port    = var.palworld_nodeport_udp
        description = "Allow IPv4 UDP ${var.palworld_nodeport_udp} to Palworld NodePort (required for games-nlb is_preserve_source)."
      }
      workers_ingress_palworld_health_nlb = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "6"
        source_type = "NETWORK_SECURITY_GROUP"
        source      = oci_core_network_security_group.games_nlb.id
        tcp_port    = var.palworld_health_nodeport_tcp
        description = "Allow games-nlb internal TCP health probes ONLY on NodePort ${var.palworld_health_nodeport_tcp}."
      }
      workers_ingress_wireguard_ipv6 = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        udp_port    = 51821
        description = "Allow IPv6 WireGuard UDP 51821 for VyOS wg-admin site-to-site tunnel."
      }
      workers_ingress_tailscale_ipv6 = {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "17"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        udp_port    = 41641
        description = "Allow IPv6 Tailscale WireGuard UDP 41641 for direct P2P tunnels with home proxies."
      }
    },
    {
      for p in ["80", "443"] : "apps_nlb_ingress_ipv4_${p}" => {
        nsg         = oci_core_network_security_group.apps_nlb.id
        direction   = "INGRESS"
        protocol    = "6"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        tcp_port    = tonumber(p)
        description = "Allow public IPv4 HTTP/HTTPS traffic to apps-nlb on TCP ${p}."
      }
    },
    {
      for p in ["80", "443"] : "apps_nlb_ingress_ipv6_${p}" => {
        nsg         = oci_core_network_security_group.apps_nlb.id
        direction   = "INGRESS"
        protocol    = "6"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        tcp_port    = tonumber(p)
        description = "Allow public IPv6 HTTP/HTTPS traffic to apps-nlb on TCP ${p}."
      }
    },
    {
      for p in [tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)] : "apps_nlb_egress_workers_${p}" => {
        nsg              = oci_core_network_security_group.apps_nlb.id
        direction        = "EGRESS"
        protocol         = "6"
        destination_type = "NETWORK_SECURITY_GROUP"
        destination      = oci_core_network_security_group.workers.id
        tcp_port         = tonumber(p)
        description      = "Allow apps-nlb health checks and forwarded TCP ${p} traffic to workers."
      }
    },
    {
      for p in [tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)] : "workers_ingress_apps_ipv4_${p}" => {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "6"
        source_type = "CIDR_BLOCK"
        source      = "0.0.0.0/0"
        tcp_port    = tonumber(p)
        description = "Allow IPv4 TCP ${p} to Envoy (required for apps-nlb is_preserve_source)."
      }
    },
    {
      for p in [tostring(var.apps_http_nodeport), tostring(var.apps_https_nodeport)] : "workers_ingress_apps_ipv6_${p}" => {
        nsg         = oci_core_network_security_group.workers.id
        direction   = "INGRESS"
        protocol    = "6"
        source_type = "CIDR_BLOCK"
        source      = "::/0"
        tcp_port    = tonumber(p)
        description = "Allow IPv6 TCP ${p} to Envoy (required for apps-nlb is_preserve_source)."
      }
    },
  )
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
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv4 egress via Internet Gateway for public NLB subnet."
  }

  route_rules {
    destination       = "::/0"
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
    network_entity_id = oci_core_nat_gateway.this.id
    description       = "Default IPv4 egress via NAT Gateway (workers carry no public IPv4)."
  }

  route_rules {
    destination       = "::/0"
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv6 egress/ingress via Internet Gateway."
  }
}

resource "oci_core_subnet" "nlb" {
  compartment_id    = local.compartment_ocid
  vcn_id            = oci_core_vcn.kube_oci.id
  cidr_block        = var.nlb_subnet_cidr
  ipv6cidr_block    = cidrsubnet(oci_core_vcn.kube_oci.ipv6cidr_blocks[0], 8, 0)
  display_name      = "kube-oci-nlb"
  dns_label         = "nlb"
  route_table_id    = oci_core_route_table.public.id
  security_list_ids = [oci_core_security_list.empty.id]
}

resource "oci_core_subnet" "workers" {
  compartment_id    = local.compartment_ocid
  vcn_id            = oci_core_vcn.kube_oci.id
  cidr_block        = var.workers_subnet_cidr
  ipv6cidr_block    = cidrsubnet(oci_core_vcn.kube_oci.ipv6cidr_blocks[0], 8, 1)
  display_name      = "kube-oci-workers"
  dns_label         = "workers"
  route_table_id    = oci_core_route_table.workers.id
  security_list_ids = [oci_core_security_list.empty.id]
}

resource "oci_core_network_security_group" "workers" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "workers-nsg"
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

moved {
  from = oci_core_network_security_group_security_rule.workers_intra_ingress
  to   = oci_core_network_security_group_security_rule.this["workers_intra_ingress"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_egress_ipv4
  to   = oci_core_network_security_group_security_rule.this["workers_egress_ipv4"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_egress_ipv6
  to   = oci_core_network_security_group_security_rule.this["workers_egress_ipv6"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_ipv4["80"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_ipv4_80"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_ipv4["443"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_ipv4_443"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_ipv6["80"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_ipv6_80"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_ipv6["443"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_ipv6_443"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_egress_workers["30080"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_egress_workers_30080"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_egress_workers["30443"]
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_egress_workers_30443"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_ipv4["30080"]
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_ipv4_30080"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_ipv4["30443"]
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_ipv4_30443"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_ipv6["30080"]
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_ipv6_30080"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_ipv6["30443"]
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_ipv6_30443"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_quic_ipv4
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_quic_ipv4"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_ingress_quic_ipv6
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_ingress_quic_ipv6"]
}

moved {
  from = oci_core_network_security_group_security_rule.apps_nlb_egress_workers_quic
  to   = oci_core_network_security_group_security_rule.this["apps_nlb_egress_workers_quic"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_quic_ipv4
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_quic_ipv4"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_apps_quic_ipv6
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_apps_quic_ipv6"]
}

moved {
  from = oci_core_network_security_group_security_rule.games_nlb_ingress_palworld_ipv4
  to   = oci_core_network_security_group_security_rule.this["games_nlb_ingress_palworld_ipv4"]
}

moved {
  from = oci_core_network_security_group_security_rule.games_nlb_egress_palworld_workers
  to   = oci_core_network_security_group_security_rule.this["games_nlb_egress_palworld_workers"]
}

moved {
  from = oci_core_network_security_group_security_rule.games_nlb_egress_palworld_health
  to   = oci_core_network_security_group_security_rule.this["games_nlb_egress_palworld_health"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_palworld_udp_ipv4
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_palworld_udp_ipv4"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_palworld_health_nlb
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_palworld_health_nlb"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_wireguard_ipv6
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_wireguard_ipv6"]
}

moved {
  from = oci_core_network_security_group_security_rule.workers_ingress_tailscale_ipv6
  to   = oci_core_network_security_group_security_rule.this["workers_ingress_tailscale_ipv6"]
}

resource "oci_core_network_security_group_security_rule" "this" {
  for_each = local.nsg_rules

  network_security_group_id = each.value.nsg
  direction                 = each.value.direction
  protocol                  = each.value.protocol
  source_type               = try(each.value.source_type, null)
  source                    = try(each.value.source, null)
  destination_type          = try(each.value.destination_type, null)
  destination               = try(each.value.destination, null)
  description               = each.value.description

  dynamic "tcp_options" {
    for_each = try(each.value.tcp_port, null) != null ? [each.value.tcp_port] : []

    content {
      destination_port_range {
        min = tcp_options.value
        max = tcp_options.value
      }
    }
  }

  dynamic "udp_options" {
    for_each = try(each.value.udp_port, null) != null ? [each.value.udp_port] : []

    content {
      destination_port_range {
        min = udp_options.value
        max = udp_options.value
      }
    }
  }
}
