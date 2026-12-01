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

resource "opnsense_interfaces_vlan" "k8s_internal_control_plane_external" {
  parent      = "vtnet0"
  tag         = 20
  priority    = 0
  device      = "vlan0.20"
  description = "vlan0.20, Internal Kubernetes Control Plane (External)"
}

resource "opnsense_interfaces_vlan" "k8s_internal_worker_external" {
  parent      = "vtnet0"
  tag         = 21
  priority    = 0
  device      = "vlan0.21"
  description = "vlan0.21, Internal Kubernetes Worker Nodes (External)"
}

resource "opnsense_interfaces_vlan" "k8s_internal_control_plane_internal" {
  parent      = "vtnet0"
  tag         = 22
  priority    = 0
  device      = "vlan0.22"
  description = "vlan0.22, Internal Kubernetes Control Plane (Internal)"
}

resource "opnsense_interfaces_vlan" "k8s_internal_worker_internal" {
  parent      = "vtnet0"
  tag         = 23
  priority    = 0
  device      = "vlan0.23"
  description = "vlan0.23, Internal Kubernetes Worker Nodes (Internal)"
}

resource "opnsense_interfaces_vlan" "k8s_external_control_plane_external" {
  parent      = "vtnet0"
  tag         = 25
  priority    = 0
  device      = "vlan0.25"
  description = "vlan0.25, External Kubernetes Control Plane (External)"
}

resource "opnsense_interfaces_vlan" "k8s_external_worker_external" {
  parent      = "vtnet0"
  tag         = 26
  priority    = 0
  device      = "vlan0.26"
  description = "vlan0.26, External Kubernetes Worker Nodes (External)"
}

resource "opnsense_interfaces_vlan" "k8s_external_control_plane_internal" {
  parent      = "vtnet0"
  tag         = 27
  priority    = 0
  device      = "vlan0.27"
  description = "vlan0.27, External Kubernetes Control Plane (Internal)"
}

resource "opnsense_interfaces_vlan" "k8s_external_worker_internal" {
  parent      = "vtnet0"
  tag         = 28
  priority    = 0
  device      = "vlan0.28"
  description = "vlan0.28, External Kubernetes Worker nodes (Internal)"
}

resource "opnsense_interfaces_vlan" "dns" {
  parent      = "vtnet0"
  tag         = 53
  priority    = 0
  device      = "vlan0.53"
  description = "vlan0.53, DNS Network"
}

resource "opnsense_interfaces_vlan" "management" {
  parent      = "vtnet0"
  tag         = 99
  priority    = 0
  device      = "vlan0.99"
  description = "vlan0.99, Management Network"
}
