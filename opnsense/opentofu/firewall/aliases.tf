resource "opnsense_firewall_alias" "haproxy" {
  name    = "HAProxy"
  type    = "host"
  content = ["10.0.14.2"]
}

resource "opnsense_firewall_alias" "technitium" {
  name        = "Technitium"
  type        = "host"
  content     = ["10.0.0.5", "10.0.0.6"]
  description = "Technitium DNS Servers"
}

resource "opnsense_firewall_alias" "internal_dns" {
  name    = "Internal_DNS"
  type    = "host"
  content = [opnsense_firewall_alias.technitium.name]
}

resource "opnsense_firewall_alias" "openbao" {
  name = "OpenBao"
  type = "host"
  content = [
    "10.0.14.10",
    "10.0.14.11",
    "10.0.14.12",
  ]
  description = "OpenBao Cluster"
}

resource "opnsense_firewall_alias" "proxmox" {
  name = "Proxmox"
  type = "host"
  content = [
    "10.0.1.201",
    "10.0.1.202",
    "10.0.1.203",
    "10.0.1.204",
    "10.0.1.205",
    "10.0.1.206",
  ]
  description = "Proxmox Hosts"
}

resource "opnsense_firewall_alias" "rfc_1918" {
  name = "RFC_1918"
  type = "network"
  content = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
  ]
  description = "Private IP Address Range"
}

resource "opnsense_firewall_alias" "ruckus_aps" {
  name        = "Ruckus_APs"
  type        = "host"
  content     = ["10.0.0.16"]
  description = "Ruckus Access Points"
}
