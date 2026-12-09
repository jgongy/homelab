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
