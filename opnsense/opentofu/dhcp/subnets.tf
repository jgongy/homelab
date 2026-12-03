resource "opnsense_kea_dhcpv4_subnet" "management" {
  subnet          = "10.0.0.0/23"
  description     = "Management Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.0.11 - 10.0.0.14",
    "10.0.0.21 - 10.0.1.200",
    "10.0.1.211 - 10.0.1.254",
  ]

  routers     = ["10.0.0.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.0.1"]
}

resource "opnsense_kea_dhcpv4_subnet" "primary" {
  subnet          = "10.0.2.0/23"
  description     = "Primary Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.2.11 - 10.0.3.254",
  ]

  routers     = ["10.0.2.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.2.1"]
}

resource "opnsense_kea_dhcpv4_subnet" "iot" {
  subnet          = "10.0.4.0/23"
  description     = "IoT Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.4.11 - 10.0.5.254",
  ]

  routers     = ["10.0.4.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.4.1"]
}

resource "opnsense_kea_dhcpv4_subnet" "guest" {
  subnet          = "10.0.8.0/23"
  description     = "Guest Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.8.11 - 10.0.9.254",
  ]

  routers     = ["10.0.8.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.8.1"]
}

resource "opnsense_kea_dhcpv4_subnet" "lan" {
  subnet          = "10.0.11.0/23"
  description     = "LAN Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.11.0 - 10.0.11.254",
  ]

  routers     = ["10.0.10.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.10.1"]
}

moved {
  from = opnsense_kea_dhcpv4_subnet.kube_control_plane_internal
  to   = opnsense_kea_dhcpv4_subnet.kube_platform_control_plane
}

resource "opnsense_kea_dhcpv4_subnet" "kube_platform_control_plane" {
  subnet          = "10.0.22.0/24"
  description     = "Platform Kubernetes Control Plane Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.22.100 - 10.0.22.199",
  ]

  routers     = ["10.0.22.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.22.1"]
}

moved {
  from = opnsense_kea_dhcpv4_subnet.kube_worker_plane_internal
  to   = opnsense_kea_dhcpv4_subnet.kube_platform_worker
}

resource "opnsense_kea_dhcpv4_subnet" "kube_platform_worker" {
  subnet          = "10.0.23.0/24"
  description     = "Platform Kubernetes Worker Pool"
  auto_collect    = false
  match_client_id = true

  pools = [
    "10.0.23.100 - 10.0.23.199",
  ]

  routers     = ["10.0.23.1"]
  dns_servers = ["10.16.0.53"]
  ntp_servers = ["10.0.23.1"]
}
