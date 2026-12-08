module "rules" {
  source = "./rules"

  interfaces              = local.interfaces
  interface_ips           = local.interface_ips
  all_internal_interfaces = local.all_internal_interfaces
  dns_anycast_interfaces  = local.dns_anycast_interfaces

  categories = {
    casting = opnsense_firewall_category.casting.id
  }

  aliases = {
    haproxy                  = opnsense_firewall_alias.haproxy.name
    haproxy_anycast          = opnsense_firewall_alias.haproxy_anycast.name
    certmate                 = opnsense_firewall_alias.certmate.name
    technitium               = opnsense_firewall_alias.technitium.name
    dns_anycast              = opnsense_firewall_alias.dns_anycast.name
    kube_platform_dns        = opnsense_firewall_alias.kube_platform_dns.name
    internal_dns             = opnsense_firewall_alias.internal_dns.name
    internal_dns_resolvers   = opnsense_firewall_alias.internal_dns_resolvers.name
    openbao                  = opnsense_firewall_alias.openbao.name
    openbao_operator         = opnsense_firewall_alias.openbao_operator.name
    proxmox                  = opnsense_firewall_alias.proxmox.name
    rfc_1918                 = opnsense_firewall_alias.rfc_1918.name
    ruckus_aps               = opnsense_firewall_alias.ruckus_aps.name
    omni                     = opnsense_firewall_alias.omni.name
    kube_platform_lb_pool    = opnsense_firewall_alias.kube_platform_lb_pool.name
    kube_hcp_pool            = opnsense_firewall_alias.kube_hcp_pool.name
    kube_tenant_vip_pool     = opnsense_firewall_alias.kube_tenant_vip_pool.name
    kube_tenant_vpc_ula      = opnsense_firewall_alias.kube_tenant_vpc_ula.name
    kube_platform_tenant_api = opnsense_firewall_alias.kube_platform_tenant_api.name
    ipv6_ula                 = opnsense_firewall_alias.ipv6_ula.name
    internal_ipv6_local      = opnsense_firewall_alias.internal_ipv6_local.name
    administrators           = opnsense_firewall_alias.administrators.name
  }
}
