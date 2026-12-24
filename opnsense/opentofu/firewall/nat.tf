resource "opnsense_firewall_nat_port_forward" "redirect_hardcoded_dns_8888" {
  enabled     = true
  sequence    = 200
  interface   = local.dns_redirect_interfaces
  ip_protocol = "inet"
  protocol    = "tcp/udp"
  log         = true
  description = "Hardcoded 8.8.8.8 DNS to Internal DNS"

  destination = {
    net  = "8.8.8.8"
    port = "domain"
  }

  target = {
    ip   = "10.16.0.53"
    port = "domain"
  }
}

# Translate WireGuard ULA IPv6 egress to a dynamic global IPv6 address on WAN
# (Hybrid Outbound NAT mode is enabled on OPNsense).
resource "opnsense_firewall_nat" "wireguard_ipv6_outbound_nat" {
  enabled     = true
  sequence    = 100
  interface   = local.interfaces.wan
  ip_protocol = "inet6"
  protocol    = "any"
  log         = false
  description = "WireGuard IPv6 Outbound NAT66"

  source = {
    net = local.interfaces.wireguard
  }

  destination = {
    invert = true
    net    = opnsense_firewall_alias.internal_ipv6_local.name
  }

  target = {
    ip = opnsense_firewall_alias.wireguard_nat66_source.name
  }
}

# Preserve UDP source ports for tenant VPC IPv6 egress so Tailscale proxies on kube-dmz
# get Endpoint-Independent NAT and establish direct IPv6 UDP WireGuard tunnels to kube-oci
# instead of falling back to DERP TCP relays.
resource "opnsense_firewall_nat" "kube_tenant_udp_static_port_nat" {
  enabled     = true
  sequence    = 105
  interface   = local.interfaces.wan
  ip_protocol = "inet6"
  protocol    = "UDP"
  static_port = true
  log         = false
  description = "Tenant VPC IPv6 Outbound NAT66 (Static-Port UDP for Tailscale)"

  source = {
    net = opnsense_firewall_alias.kube_tenant_vpc_ula.name
  }

  destination = {
    invert = true
    net    = opnsense_firewall_alias.internal_ipv6_local.name
  }

  target = {
    ip = opnsense_firewall_alias.internal_nat66_source.name
  }
}

resource "opnsense_firewall_nat" "ula_ipv6_outbound_nat" {
  enabled     = true
  sequence    = 110
  interface   = local.interfaces.wan
  ip_protocol = "inet6"
  protocol    = "any"
  log         = false
  description = "Internal ULA IPv6 Outbound NAT66"

  source = {
    net = opnsense_firewall_alias.ipv6_ula.name
  }

  destination = {
    invert = true
    net    = opnsense_firewall_alias.internal_ipv6_local.name
  }

  target = {
    ip = opnsense_firewall_alias.internal_nat66_source.name
  }
}
