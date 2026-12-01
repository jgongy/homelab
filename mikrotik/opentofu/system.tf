resource "routeros_system_identity" "identity" {
  name = "CRS304"
}

resource "routeros_system_clock" "clock" {
  time_zone_name       = "America/New_York"
  time_zone_autodetect = true
}
