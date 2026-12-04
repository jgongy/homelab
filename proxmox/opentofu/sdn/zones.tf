resource "proxmox_sdn_zone_vxlan" "vpczone" {
  id  = "vpczone"
  mtu = 1446
  peers = [
    "10.0.1.201",
    "10.0.1.202",
    "10.0.1.203",
    "10.0.1.204",
    "10.0.1.205",
    "10.0.1.206",
  ]
}
