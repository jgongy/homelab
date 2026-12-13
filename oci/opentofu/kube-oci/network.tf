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
    description       = "Default IPv4 egress via Internet Gateway (required for Always Free without paid NAT GW)."
  }

  route_rules {
    destination       = "::/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.this.id
    description       = "Default IPv6 egress via Internet Gateway."
  }
}

resource "oci_core_subnet" "workers" {
  compartment_id             = local.compartment_ocid
  vcn_id                     = oci_core_vcn.kube_oci.id
  cidr_block                 = var.workers_subnet_cidr
  ipv6cidr_block             = cidrsubnet(oci_core_vcn.kube_oci.ipv6cidr_blocks[0], 8, 1)
  display_name               = "kube-oci-workers"
  dns_label                  = "workers"
  route_table_id             = oci_core_route_table.public.id
  security_list_ids          = [oci_core_security_list.empty.id]
  prohibit_public_ip_on_vnic = false
  prohibit_internet_ingress  = false
}

resource "oci_core_network_security_group" "workers" {
  compartment_id = local.compartment_ocid
  vcn_id         = oci_core_vcn.kube_oci.id
  display_name   = "workers-nsg"
}

# Zero 0.0.0.0/0 or ::/0 ingress rules: workers are reachable only via outbound Tailscale WireGuard/DERP
# tunnels and east-west between members of workers-nsg.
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
