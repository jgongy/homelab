module "rules" {
  source = "./rules"

  interfaces              = local.interfaces
  interface_ips           = local.interface_ips
  all_internal_interfaces = local.all_internal_interfaces

  categories = {
    casting = opnsense_firewall_category.casting.id
  }

  aliases = {
    haproxy      = opnsense_firewall_alias.haproxy.name
    technitium   = opnsense_firewall_alias.technitium.name
    internal_dns = opnsense_firewall_alias.internal_dns.name
    openbao      = opnsense_firewall_alias.openbao.name
    proxmox      = opnsense_firewall_alias.proxmox.name
    rfc_1918     = opnsense_firewall_alias.rfc_1918.name
    ruckus_aps   = opnsense_firewall_alias.ruckus_aps.name
  }
}
