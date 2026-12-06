resource "opnsense_kea_dhcpv4_reservation" "pc_windows" {
  subnet_id   = opnsense_kea_dhcpv4_subnet.primary.id
  ip_address  = "10.0.2.2"
  mac_address = "2C:F0:5D:0E:33:61"
  description = "PC (Windows)"
}

resource "opnsense_kea_dhcpv4_reservation" "kube_platform_controller_00" {
  subnet_id   = opnsense_kea_dhcpv4_subnet.kube_platform_control_plane.id
  ip_address  = "10.0.22.11"
  mac_address = "BC:24:11:62:61:82"
  description = "Platform Kubernetes Control Plane 00."
}

resource "opnsense_kea_dhcpv4_reservation" "tv_tcl_65q750g" {
  subnet_id   = opnsense_kea_dhcpv4_subnet.iot.id
  ip_address  = "10.0.4.9"
  mac_address = "08:C3:B3:EC:FD:E1"
  description = "TCL 65Q750G TV (Ethernet)."
}
