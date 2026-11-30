resource "opnsense_firewall_filter" "lan_mikrotik_broadcast" {
  enabled     = true
  sequence    = 31
  description = "MikroTik Switch to Broadcast Address"

  interface = {
    interface = [var.interfaces.lan]
  }

  filter = {
    action      = "pass"
    direction   = "in"
    quick       = true
    ip_protocol = "inet"
    protocol    = "UDP"
    log         = false

    source = {
      net = "10.0.0.10"
    }

    destination = {
      net = "255.255.255.255/32"
    }
  }
}
