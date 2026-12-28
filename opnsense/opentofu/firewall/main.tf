module "rules" {
  source = "./rules"

  interfaces             = local.interfaces
  interface_ips          = local.interface_ips
  dns_anycast_interfaces = local.dns_anycast_interfaces

  categories = {
    casting = opnsense_firewall_category.casting.id
  }

  aliases = {
    haproxy                    = opnsense_firewall_alias.haproxy.name
    haproxy_anycast            = opnsense_firewall_alias.haproxy_anycast.name
    certmate                   = opnsense_firewall_alias.certmate.name
    technitium                 = opnsense_firewall_alias.technitium.name
    dns_anycast                = opnsense_firewall_alias.dns_anycast.name
    kube_platform_dns          = opnsense_firewall_alias.kube_platform_dns.name
    openbao                    = opnsense_firewall_alias.openbao.name
    openbao_operator           = opnsense_firewall_alias.openbao_operator.name
    proxmox                    = opnsense_firewall_alias.proxmox.name
    rfc_1918                   = opnsense_firewall_alias.rfc_1918.name
    ipv4_non_global            = opnsense_firewall_alias.ipv4_non_global.name
    ruckus_aps                 = opnsense_firewall_alias.ruckus_aps.name
    mikrotik                   = opnsense_firewall_alias.mikrotik.name
    cert_sync                  = opnsense_firewall_alias.cert_sync.name
    omni                       = opnsense_firewall_alias.omni.name
    kube_platform_lb_pool      = opnsense_firewall_alias.kube_platform_lb_pool.name
    kube_hcp_pool              = opnsense_firewall_alias.kube_hcp_pool.name
    kube_tenant_vip_pool       = opnsense_firewall_alias.kube_tenant_vip_pool.name
    kube_platform_api          = opnsense_firewall_alias.kube_platform_api.name
    kube_platform_auth         = opnsense_firewall_alias.kube_platform_auth.name
    kube_platform_tenant_api   = opnsense_firewall_alias.kube_platform_tenant_api.name
    kube_platform_workers      = opnsense_firewall_alias.kube_platform_workers.name
    kube_platform_iap_workers  = opnsense_firewall_alias.kube_platform_iap_workers.name
    kube_platform_bgp_speakers = opnsense_firewall_alias.kube_platform_bgp_speakers.name
    kube_home_bgp_speakers     = opnsense_firewall_alias.kube_home_bgp_speakers.name
    kube_home_egress_gateways  = opnsense_firewall_alias.kube_home_egress_gateways.name
    kube_oci_wireguard         = opnsense_firewall_alias.kube_oci_wireguard.name
    ports_http_https           = opnsense_firewall_alias.ports_http_https.name
    ports_haproxy_anycast      = opnsense_firewall_alias.ports_haproxy_anycast.name
    ports_ssh_https            = opnsense_firewall_alias.ports_ssh_https.name
    ports_proxmox_admin        = opnsense_firewall_alias.ports_proxmox_admin.name
    ports_mikrotik_admin       = opnsense_firewall_alias.ports_mikrotik_admin.name
    ports_ruckus_admin         = opnsense_firewall_alias.ports_ruckus_admin.name
    ports_technitium_admin     = opnsense_firewall_alias.ports_technitium_admin.name
    ports_non_dns              = opnsense_firewall_alias.ports_non_dns.name
    ipv6_ula                   = opnsense_firewall_alias.ipv6_ula.name
    internal_ipv6_local        = opnsense_firewall_alias.internal_ipv6_local.name
    administrators             = opnsense_firewall_alias.administrators.name
  }
}
