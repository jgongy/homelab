locals {
  interfaces = {
    wan                         = "wan"
    lan                         = "lan"
    primary                     = "opt1"
    iot                         = "opt2"
    guest                       = "opt3"
    management                  = "opt4"
    kube_platform_control_plane = "opt5"
    kube_platform_worker        = "opt6"
    software                    = "opt7"
    wireguard                   = "opt8"
    dns                         = "opt9"
    kube_tenant                 = "opt10"
    haproxy                     = "opt11"
    tailscale                   = "opt12"
  }

  interface_ips = {
    wan                         = "wanip"
    primary                     = "opt1ip"
    iot                         = "opt2ip"
    guest                       = "opt3ip"
    management                  = "opt4ip"
    kube_platform_control_plane = "opt5ip"
    kube_platform_worker        = "opt6ip"
    software                    = "opt7ip"
    wireguard                   = "opt8ip"
    dns                         = "opt9ip"
    kube_tenant                 = "opt10ip"
    haproxy                     = "opt11ip"
    tailscale                   = "opt12ip"
  }

  all_internal_interfaces = [
    local.interfaces.lan,
    local.interfaces.primary,
    local.interfaces.iot,
    local.interfaces.guest,
    local.interfaces.management,
    local.interfaces.kube_platform_control_plane,
    local.interfaces.kube_platform_worker,
    local.interfaces.software,
    local.interfaces.wireguard,
    local.interfaces.dns,
    local.interfaces.kube_tenant,
    local.interfaces.haproxy,
    local.interfaces.tailscale,
  ]

  dns_anycast_interfaces = [
    for iface in local.all_internal_interfaces : iface
    if iface != local.interfaces.kube_tenant
  ]

  dns_redirect_interfaces = [
    for iface in local.all_internal_interfaces : iface
    if !contains([local.interfaces.kube_tenant, local.interfaces.dns], iface)
  ]
}
