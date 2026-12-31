module "vm" {
  source = "../../opentofu/vm/incus"

  nodes = {
    "certmate-00" = {
      remote             = "control"
      target             = "beelink-eq14-01"
      fqdn               = "node-00.certmate.internal.jackie.gg"
      cpu                = 1
      memory             = "1GiB"
      disk_size          = "16GiB"
      autostart_priority = 85
      ipv6_address       = "fd0d:5283:9200:a000::24/64"
      ipv6_gateway       = "fd0d:5283:9200:a000::1"
    }
  }
}
