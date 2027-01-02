locals {
  mikrotik_admin_addresses = "10.0.0.0/23,10.0.2.0/23,10.0.30.0/24,fd0d:5283:9200:1000::/64,fd0d:5283:9200:2000::/64,fd0d:5283:9200:3000::/64"

  ip_services = {
    www-ssl = { port = 443, disabled = false, certificate = "crs304-tls", tls_version = "only-1.2" }
    www     = { port = 80, disabled = true }
    ssh     = { port = 22, disabled = false }
    winbox  = { port = 8291, disabled = false }
    telnet  = { port = 23, disabled = true }
    ftp     = { port = 21, disabled = true }
    api     = { port = 8728, disabled = true }
    api-ssl = { port = 8729, disabled = true }
  }
}

resource "routeros_system_identity" "identity" {
  name = "CRS304"
}

resource "routeros_system_clock" "clock" {
  time_zone_name       = "America/New_York"
  time_zone_autodetect = true
}

moved {
  from = routeros_ip_service.www_ssl
  to   = routeros_ip_service.this["www-ssl"]
}

moved {
  from = routeros_ip_service.www
  to   = routeros_ip_service.this["www"]
}

moved {
  from = routeros_ip_service.ssh
  to   = routeros_ip_service.this["ssh"]
}

moved {
  from = routeros_ip_service.winbox
  to   = routeros_ip_service.this["winbox"]
}

moved {
  from = routeros_ip_service.telnet
  to   = routeros_ip_service.this["telnet"]
}

moved {
  from = routeros_ip_service.ftp
  to   = routeros_ip_service.this["ftp"]
}

moved {
  from = routeros_ip_service.api
  to   = routeros_ip_service.this["api"]
}

moved {
  from = routeros_ip_service.api_ssl
  to   = routeros_ip_service.this["api-ssl"]
}

resource "routeros_ip_service" "this" {
  for_each = local.ip_services

  numbers     = each.key
  port        = each.value.port
  disabled    = each.value.disabled
  certificate = try(each.value.certificate, null)
  tls_version = try(each.value.tls_version, null)
  address     = local.mikrotik_admin_addresses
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
