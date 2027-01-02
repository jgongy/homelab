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

locals {
  default_profiles = {
    underlay               = { remote = "control", project = incus_project.underlay.name }
    infrastructure_control = { remote = "control", project = incus_project.infrastructure["control"].name }
    infrastructure_compute = { remote = "compute", project = incus_project.infrastructure["compute"].name }
    kube_platform_control  = { remote = "control", project = incus_project.kube_platform_control.name }
    kube_platform          = { remote = "compute", project = incus_project.kube_platform.name }
    kube_home              = { remote = "compute", project = incus_project.kube_home.name }
  }
}

moved {
  from = incus_profile.underlay_default
  to   = incus_profile.default["underlay"]
}

moved {
  from = incus_profile.infrastructure_default["control"]
  to   = incus_profile.default["infrastructure_control"]
}

moved {
  from = incus_profile.infrastructure_default["compute"]
  to   = incus_profile.default["infrastructure_compute"]
}

moved {
  from = incus_profile.kube_platform_control_default
  to   = incus_profile.default["kube_platform_control"]
}

moved {
  from = incus_profile.kube_platform_default
  to   = incus_profile.default["kube_platform"]
}

moved {
  from = incus_profile.kube_home_default
  to   = incus_profile.default["kube_home"]
}

resource "incus_profile" "default" {
  for_each = local.default_profiles

  remote  = each.value.remote
  project = each.value.project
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
