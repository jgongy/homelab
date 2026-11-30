locals {
  interfaces = {
    lan        = "lan"
    primary    = "opt1"
    iot        = "opt2"
    guest      = "opt3"
    management = "opt4"
    software   = "opt7"
  }

  interface_ips = {
    primary    = "opt1ip"
    iot        = "opt2ip"
    guest      = "opt3ip"
    management = "opt4ip"
    software   = "opt7ip"
  }

  all_internal_interfaces = [
    local.interfaces.lan,
    local.interfaces.primary,
    local.interfaces.iot,
    local.interfaces.guest,
    local.interfaces.management,
    local.interfaces.software,
  ]
}
