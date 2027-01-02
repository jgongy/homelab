moved {
  from = module.container.incus_instance.container
  to   = module.container.incus_instance.this
}

module "container" {
  source = "../../opentofu/instance/incus"
  type   = "container"

  nodes = {
    "certmate-00" = {
      target             = "beelink-eq14-01"
      fqdn               = "node-00.certmate.internal.jackie.gg"
      disk_size          = "16GiB"
      autostart_priority = 85
      nesting            = true
      ipv6_address       = "fd0d:5283:9200:a000::24/64"
      ipv6_gateway       = "fd0d:5283:9200:a000::1"
    }
  }
}
