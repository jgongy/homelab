resource "opnsense_firewall_filter" "wan_wireguard_ipv4" {
  enabled     = true
  sequence    = 10
  description = "Allow WireGuard Road-Warrior VPN (IPv4)"

  interface = {
    interface = [var.interfaces.wan]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "UDP"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      net  = var.interface_ips.wan
      port = "51820"
    }
  }
}

# On Verizon FiOS DHCPv6-PD, WAN holds only link-local IPv6 while opt1 holds the tracked global IPv6 address.
resource "opnsense_firewall_filter" "wan_wireguard_ipv6" {
  enabled     = true
  sequence    = 11
  description = "Allow WireGuard Road-Warrior VPN (IPv6)"

  interface = {
    interface = [var.interfaces.wan]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet6"
    protocol    = "UDP"
    log         = true

    source = {
      net = "any"
    }

    destination = {
      net  = var.interface_ips.primary
      port = "51820"
    }
  }
}
