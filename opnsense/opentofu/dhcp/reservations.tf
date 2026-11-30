resource "opnsense_kea_dhcpv4_reservation" "pc_windows" {
  subnet_id   = opnsense_kea_dhcpv4_subnet.primary.id
  ip_address  = "10.0.2.2"
  mac_address = "2C:F0:5D:0E:33:61"
  description = "PC (Windows)"
}
