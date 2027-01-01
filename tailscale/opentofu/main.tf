locals {
  advertised_routes = [
    "10.0.0.0/23",
    "10.0.2.0/23",
    "10.0.4.0/23",
    "10.0.30.0/24",
    "10.0.53.0/24",
    "10.16.0.53/32",
    "fd0d:5283:9200::/48",
  ]
}

data "vault_kv_secret_v2" "homelab_routers" {
  mount = "infra"
  name  = "tailscale/homelab-routers"
}

resource "incus_storage_volume" "state" {
  for_each = var.tailscale_nodes

  remote      = "control"
  project     = "underlay"
  pool        = "local"
  target      = each.value.target
  name        = "${each.key}-state"
  description = "Persistent Tailscale state for ${each.key}."

  config = {
    size = "1GiB"
  }
}

resource "incus_instance" "tailscale" {
  for_each = var.tailscale_nodes

  remote  = "control"
  project = "underlay"
  name    = each.key
  image   = "ghcr:tailscale/tailscale:v${var.tailscale_version}"
  type    = "container"
  target  = each.value.target
  running = true

  config = {
    "boot.autostart"                            = "true"
    "boot.autostart.priority"                   = "85"
    "limits.cpu"                                = "1"
    "limits.memory"                             = "256MiB"
    "linux.sysctl.net.ipv4.ip_forward"          = "1"
    "linux.sysctl.net.ipv6.conf.all.forwarding" = "1"
    "oci.dns.nameservers"                       = "10.16.0.53,fd0d:5283:9200:53::53"
    "oci.dns.search"                            = "internal"
    "environment.TS_AUTHKEY"                    = data.vault_kv_secret_v2.homelab_routers.data[each.value.auth_key_key]
    "environment.TS_AUTH_ONCE"                  = "true"
    "environment.TS_HOSTNAME"                   = each.key
    "environment.TS_USERSPACE"                  = "false"
    "environment.TS_DEBUG_FIREWALL_MODE"        = "nftables"
    "environment.TS_STATE_DIR"                  = "/var/lib/tailscale"
    "environment.TS_SOCKET"                     = "/var/run/tailscale/tailscaled.sock"
    "environment.TS_ACCEPT_DNS"                 = "false"
    "environment.TS_ENABLE_HEALTH_CHECK"        = "true"
    "environment.TS_LOCAL_ADDR_PORT"            = "127.0.0.1:9002"
    "environment.TS_ROUTES"                     = join(",", local.advertised_routes)
    "environment.TS_EXTRA_ARGS"                 = "--advertise-exit-node"
  }

  device {
    name = "root"
    type = "disk"
    properties = {
      path = "/"
      pool = "local"
      size = "1GiB"
    }
  }

  device {
    name = "eth0"
    type = "nic"
    properties = {
      nictype        = "bridged"
      parent         = "lan0"
      vlan           = "99"
      "ipv4.address" = each.value.ipv4_address
      "ipv4.gateway" = "10.0.0.1"
      "ipv6.address" = each.value.ipv6_address
      "ipv6.gateway" = "fd0d:5283:9200:1000::1"
    }
  }

  device {
    name = "tun"
    type = "unix-char"
    properties = {
      path = "/dev/net/tun"
    }
  }

  device {
    name = "state"
    type = "disk"
    properties = {
      pool   = "local"
      source = incus_storage_volume.state[each.key].name
      path   = "/var/lib/tailscale"
    }
  }
}
