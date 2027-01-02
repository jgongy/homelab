moved {
  from = module.vm.incus_instance.vm
  to   = module.vm.incus_instance.this
}

module "vm" {
  source = "../../opentofu/instance/incus"

  nodes = {
    "omni-00" = {
      remote             = "control"
      target             = "beelink-eq14-00"
      fqdn               = "node-00.omni.talos.internal.jackie.gg"
      cpu                = 2
      memory             = "2GiB"
      disk_size          = "64GiB"
      autostart_priority = 75
      ipv6_address       = "fd0d:5283:9200:a000::80/64"
      ipv6_gateway       = "fd0d:5283:9200:a000::1"
    }
  }
}
