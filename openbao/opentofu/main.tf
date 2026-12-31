module "vm" {
  source = "../../opentofu/vm/incus"

  nodes = {
    "openbao-operator-00" = {
      remote             = "control"
      target             = "beelink-eq14-01"
      fqdn               = "node-00.operator.openbao.internal.jackie.gg"
      cpu                = 1
      memory             = "1GiB"
      disk_size          = "8GiB"
      autostart_priority = 85
      ipv6_address       = "fd0d:5283:9200:a000::17/64"
      ipv6_gateway       = "fd0d:5283:9200:a000::1"
    }
    "openbao-00" = {
      remote             = "compute"
      target             = "hp-prodesk-600-00"
      fqdn               = "node-00.openbao.internal.jackie.gg"
      cpu                = 1
      memory             = "1GiB"
      disk_size          = "8GiB"
      autostart_priority = 80
      ipv6_address       = "fd0d:5283:9200:a100::10/64"
      ipv6_gateway       = "fd0d:5283:9200:a100::1"
    }
    "openbao-01" = {
      remote             = "compute"
      target             = "hp-prodesk-600-01"
      fqdn               = "node-01.openbao.internal.jackie.gg"
      cpu                = 1
      memory             = "1GiB"
      disk_size          = "8GiB"
      autostart_priority = 80
      ipv6_address       = "fd0d:5283:9200:a100::11/64"
      ipv6_gateway       = "fd0d:5283:9200:a100::1"
    }
    "openbao-02" = {
      remote             = "compute"
      target             = "hp-prodesk-600-02"
      fqdn               = "node-02.openbao.internal.jackie.gg"
      cpu                = 1
      memory             = "1GiB"
      disk_size          = "8GiB"
      autostart_priority = 80
      ipv6_address       = "fd0d:5283:9200:a100::12/64"
      ipv6_gateway       = "fd0d:5283:9200:a100::1"
    }
  }
}
