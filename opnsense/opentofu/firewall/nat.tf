resource "opnsense_firewall_nat_port_forward" "redirect_hardcoded_dns_8888" {
  enabled     = true
  sequence    = 200
  interface   = local.all_internal_interfaces
  ip_protocol = "inet"
  protocol    = "tcp/udp"
  log         = true
  description = "Hardcoded 8.8.8.8 DNS to Internal DNS"

  destination = {
    net  = "8.8.8.8"
    port = "domain"
  }

  target = {
    ip   = opnsense_firewall_alias.internal_dns.name
    port = "domain"
  }
}
