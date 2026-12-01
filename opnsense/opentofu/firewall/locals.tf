locals {
  interfaces = {
    wan                         = "wan"
    lan                         = "lan"
    primary                     = "opt1"
    iot                         = "opt2"
    guest                       = "opt3"
    management                  = "opt4"
    kube_control_plane_internal = "opt5"
    kube_worker_plane_internal  = "opt6"
    software                    = "opt7"
    wireguard                   = "opt8"
    dns                         = "opt9"
  }

  interface_ips = {
    wan                         = "wanip"
    primary                     = "opt1ip"
    iot                         = "opt2ip"
    guest                       = "opt3ip"
    management                  = "opt4ip"
    kube_control_plane_internal = "opt5ip"
    kube_worker_plane_internal  = "opt6ip"
    software                    = "opt7ip"
    wireguard                   = "opt8ip"
    dns                         = "opt9ip"
  }

  all_internal_interfaces = [
    local.interfaces.lan,
    local.interfaces.primary,
    local.interfaces.iot,
    local.interfaces.guest,
    local.interfaces.management,
    local.interfaces.kube_control_plane_internal,
    local.interfaces.kube_worker_plane_internal,
    local.interfaces.software,
    local.interfaces.wireguard,
    local.interfaces.dns,
  ]
}
