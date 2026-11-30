resource "proxmox_replication" "opnsense" {
  id       = "125-0"
  type     = "local"
  target   = "beelink-eq14-2"
  schedule = "*/10"
  comment  = "OPNSense Replica for HA"
}
