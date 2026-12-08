resource "opnsense_interfaces_vlan" "primary" {
  parent      = "vtnet0"
  tag         = 2
  priority    = 0
  device      = "vlan0.02"
  description = "vlan0.02, Primary Network"
}

resource "opnsense_interfaces_vlan" "iot" {
  parent      = "vtnet0"
  tag         = 4
  priority    = 0
  device      = "vlan0.04"
  description = "vlan0.04, IoT Network"
}

resource "opnsense_interfaces_vlan" "guest" {
  parent      = "vtnet0"
  tag         = 8
  priority    = 0
  device      = "vlan0.08"
  description = "vlan0.08, Guest Network"
}

resource "opnsense_interfaces_vlan" "software" {
  parent      = "vtnet0"
  tag         = 14
  priority    = 0
  device      = "vlan0.14"
  description = "vlan0.14, Software Network"
}

moved {
  from = opnsense_interfaces_vlan.k8s_internal_control_plane_internal
  to   = opnsense_interfaces_vlan.k8s_platform_control_plane
}

resource "opnsense_interfaces_vlan" "k8s_platform_control_plane" {
  parent      = "vtnet0"
  tag         = 22
  priority    = 0
  device      = "vlan0.22"
  description = "vlan0.22, Platform Kubernetes Control Plane"
}

moved {
  from = opnsense_interfaces_vlan.k8s_internal_worker_internal
  to   = opnsense_interfaces_vlan.k8s_platform_worker
}

resource "opnsense_interfaces_vlan" "k8s_platform_worker" {
  parent      = "vtnet0"
  tag         = 23
  priority    = 0
  device      = "vlan0.23"
  description = "vlan0.23, Platform Kubernetes Worker Nodes"
}

resource "opnsense_interfaces_vlan" "cloud_transit" {
  parent      = "vtnet0"
  tag         = 40
  priority    = 0
  device      = "vlan0.40"
  description = "vlan0.40, Cloud Tenant Transit"
}

resource "opnsense_interfaces_vlan" "dns" {
  parent      = "vtnet0"
  tag         = 53
  priority    = 0
  device      = "vlan0.53"
  description = "vlan0.53, DNS Network"
}

resource "opnsense_interfaces_vlan" "haproxy" {
  parent      = "vtnet0"
  tag         = 80
  priority    = 0
  device      = "vlan0.80"
  description = "vlan0.80, HAProxy Network"
}

resource "opnsense_interfaces_vlan" "management" {
  parent      = "vtnet0"
  tag         = 99
  priority    = 0
  device      = "vlan0.99"
  description = "vlan0.99, Management Network"
}

resource "opnsense_interfaces_vlan" "tailscale" {
  parent      = "vtnet0"
  tag         = 3478
  priority    = 0
  device      = "vlan0.3478"
  description = "vlan0.3478, Tailscale Network"
}
