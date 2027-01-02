moved {
  from = module.technitium.incus_instance.vm
  to   = module.technitium.incus_instance.this
}

module "technitium" {
  source = "../../opentofu/instance/incus"

  project                   = incus_project.underlay.name
  admin_ssh_public_key_file = var.admin_ssh_public_key_file

  nodes = {
    for name, config in var.technitium_nodes : name => {
      remote             = "control"
      target             = config.target
      fqdn               = "${name}.dns.internal.jackie.gg"
      memory             = "1536MiB"
      autostart_priority = 90
      ipv4_address       = config.ipv4_address
      ipv4_gateway       = "10.0.53.1"
      ipv6_address       = config.ipv6_address
      ipv6_gateway       = "fd0d:5283:9200:5300::1"
      dns_servers = [
        "fd0d:5283:9200:53::53",
        "10.16.0.53",
        config.peer_dns_v6,
      ]
      nic = {
        nictype = "bridged"
        parent  = "lan0"
        vlan    = "53"
      }
    }
  }
}
