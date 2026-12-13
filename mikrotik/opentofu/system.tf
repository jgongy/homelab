locals {
  mikrotik_admin_addresses = "10.0.0.0/23,10.0.2.0/23,10.0.30.0/24,10.0.34.0/24,fd0d:5283:9200:1000::/64,fd0d:5283:9200:2000::/64,fd0d:5283:9200:3000::/64,fd0d:5283:9200:3478::/64"
}

resource "routeros_system_identity" "identity" {
  name = "CRS304"
}

resource "routeros_system_clock" "clock" {
  time_zone_name       = "America/New_York"
  time_zone_autodetect = true
}

resource "routeros_ip_service" "www_ssl" {
  numbers     = "www-ssl"
  port        = 443
  disabled    = false
  certificate = "crs304-tls"
  tls_version = "only-1.2"
  address     = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "www" {
  numbers  = "www"
  port     = 80
  disabled = true
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "ssh" {
  numbers  = "ssh"
  port     = 22
  disabled = false
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "winbox" {
  numbers  = "winbox"
  port     = 8291
  disabled = false
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "telnet" {
  numbers  = "telnet"
  port     = 23
  disabled = true
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "ftp" {
  numbers  = "ftp"
  port     = 21
  disabled = true
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "api" {
  numbers  = "api"
  port     = 8728
  disabled = true
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_service" "api_ssl" {
  numbers  = "api-ssl"
  port     = 8729
  disabled = true
  address  = local.mikrotik_admin_addresses
}

resource "routeros_ip_ssh_server" "ssh" {
  strong_crypto      = true
  forwarding_enabled = "no"
  host_key_type      = "ed25519"
}

resource "routeros_ipv6_settings" "ipv6" {
  accept_router_advertisements = "no"
  accept_redirects             = "no"
}

resource "routeros_tool_mac_server" "mac_server" {
  allowed_interface_list = "none"
}

resource "routeros_tool_mac_server_winbox" "mac_winbox" {
  allowed_interface_list = "none"
}

resource "routeros_tool_mac_server_ping" "mac_ping" {
  enabled = false
}

resource "routeros_ip_neighbor_discovery_settings" "discovery" {
  discover_interface_list = "none"
}
