resource "incus_project" "underlay" {
  remote      = "control"
  name        = "underlay"
  description = "Underlay routing, DNS, and cluster management VMs on control."

  config = {
    "features.images"          = "false"
    "features.networks"        = "false"
    "features.networks.zones"  = "false"
    "features.profiles"        = "true"
    "features.storage.buckets" = "false"
    "features.storage.volumes" = "true"
  }
}

resource "incus_profile" "underlay_default" {
  remote  = "control"
  project = incus_project.underlay.name
  name    = "default"

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
    }
  }
}

resource "incus_project" "infrastructure" {
  for_each = toset(["control", "compute"])

  remote      = each.key
  name        = "infrastructure"
  description = "Infrastructure VMs attached to the OVN infrastructure VPC."

  config = {
    "features.images"          = "false"
    "features.networks"        = "false"
    "features.networks.zones"  = "false"
    "features.profiles"        = "true"
    "features.storage.buckets" = "false"
    "features.storage.volumes" = "true"
  }
}

resource "incus_profile" "infrastructure_default" {
  for_each = incus_project.infrastructure

  remote  = each.key
  project = each.value.name
  name    = "default"

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
    }
  }
}

resource "incus_project" "kube_platform_control" {
  depends_on = [incus_network.uplink_vlan88]

  remote      = "control"
  name        = "kube-platform"
  description = "Restricted Talos/Kubernetes platform management control-plane project."

  config = {
    "features.images"                  = "true"
    "features.networks"                = "true"
    "features.networks.zones"          = "false"
    "features.profiles"                = "true"
    "features.storage.buckets"         = "false"
    "features.storage.volumes"         = "true"
    "restricted"                       = "true"
    "restricted.cluster.target"        = "allow"
    "restricted.devices.disk"          = "managed"
    "restricted.devices.nic"           = "allow"
    "restricted.networks.integrations" = "homelab-ic"
    "restricted.networks.subnets"      = "uplink-vlan88:fd0d:5283:9200:ca20::/63"
    "restricted.networks.uplinks"      = "uplink-vlan88"
  }
}

resource "incus_profile" "kube_platform_control_default" {
  remote  = "control"
  project = incus_project.kube_platform_control.name
  name    = "default"

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
    }
  }
}

resource "incus_project" "kube_platform" {
  depends_on = [incus_network.uplink_vlan88]

  remote      = "compute"
  name        = "kube-platform"
  description = "Restricted Talos/Kubernetes platform management cluster project."

  config = {
    "features.images"                  = "true"
    "features.networks"                = "true"
    "features.networks.zones"          = "false"
    "features.profiles"                = "true"
    "features.storage.buckets"         = "false"
    "features.storage.volumes"         = "true"
    "restricted"                       = "true"
    "restricted.cluster.target"        = "allow"
    "restricted.devices.disk"          = "managed"
    "restricted.devices.nic"           = "allow"
    "restricted.networks.integrations" = "homelab-ic"
    "restricted.networks.subnets"      = "uplink-vlan88:fd0d:5283:9200:ca00::/60,uplink-vlan88:fd0d:5283:9200:ca10::/64"
    "restricted.networks.uplinks"      = "uplink-vlan88"
    "restricted.snapshots"             = "allow"
  }
}

resource "incus_profile" "kube_platform_default" {
  remote  = "compute"
  project = incus_project.kube_platform.name
  name    = "default"

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
    }
  }
}

resource "incus_project" "kube_home" {
  depends_on = [incus_network.uplink_vlan88]

  remote      = "compute"
  name        = "kube-home"
  description = "Restricted Talos/Kubernetes home cluster project with iGPU passthrough."

  config = {
    "features.images"             = "true"
    "features.networks"           = "true"
    "features.networks.zones"     = "false"
    "features.profiles"           = "true"
    "features.storage.buckets"    = "false"
    "features.storage.volumes"    = "true"
    "restricted"                  = "true"
    "restricted.cluster.target"   = "allow"
    "restricted.devices.disk"     = "managed"
    "restricted.devices.nic"      = "allow"
    "restricted.devices.gpu"      = "allow"
    "restricted.networks.subnets" = "uplink-vlan88:fd0d:5283:9200:8900::/56"
    "restricted.networks.uplinks" = "uplink-vlan88"
    "restricted.snapshots"        = "allow"
  }
}

resource "incus_profile" "kube_home_default" {
  remote  = "compute"
  project = incus_project.kube_home.name
  name    = "default"

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
    }
  }
}
