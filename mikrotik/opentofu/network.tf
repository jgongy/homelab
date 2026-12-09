# Bound to slave interface ether1 in live RouterOS config (actual-interface resolves to bridge).
resource "routeros_ip_address" "management" {
  address   = "10.0.0.10/23"
  interface = "ether1"
}

resource "routeros_ipv6_address" "management_ula" {
  address   = "fd0d:5283:9200:1000::81/64"
  interface = routeros_interface_bridge.bridge.name
  advertise = false
  comment   = "IPv6 ULA Static IP"
}

resource "routeros_ip_route" "default" {
  dst_address = "0.0.0.0/0"
  gateway     = "10.0.0.1"
  distance    = 1
}

resource "routeros_ipv6_route" "default" {
  dst_address = "::/0"
  gateway     = "fd0d:5283:9200:1000::1"
  distance    = 1
}

# routeros_ip_dns does not support tofu import; applying once after granting write adopts the identical live settings in place.
resource "routeros_ip_dns" "dns" {
  servers               = ["fd0d:5283:9200:53::53"]
  allow_remote_requests = false
}
