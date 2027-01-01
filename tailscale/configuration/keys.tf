resource "tailscale_tailnet_key" "kamaji_oci_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:kamaji-oci"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for kamaji-oci proxy"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_metrics_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-metrics"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-metrics proxy"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_zot_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-zot"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-zot proxy"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_edge_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-edge"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-edge proxy"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_vpn_egress_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-vpn-egress"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-vpn-egress proxy"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_prowlarr_proxy" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-prowlarr-proxy"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-prowlarr-proxy on kube-dmz"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "oci_prowlarr" {
  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:oci-prowlarr"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for oci-prowlarr on kube-oci"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "kube_oci_workers" {
  for_each = toset(["00", "01"])

  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:kube-oci"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for kube-oci-worker-${each.key}"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "homelab_routers" {
  for_each = toset(["00", "01"])

  reusable            = false
  ephemeral           = false
  preauthorized       = true
  tags                = ["tag:homelab-router"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for tailscale-${each.key}"

  depends_on = [tailscale_acl.this]
}

data "tailscale_devices" "kamaji_oci" {
  filter {
    name   = "hostname"
    values = ["kamaji-oci"]
  }
}

data "tailscale_devices" "oci_metrics" {
  filter {
    name   = "hostname"
    values = ["oci-metrics"]
  }
}

data "tailscale_devices" "oci_zot" {
  filter {
    name   = "hostname"
    values = ["oci-zot"]
  }
}

data "tailscale_devices" "oci_edge" {
  filter {
    name   = "hostname"
    values = ["oci-edge"]
  }
}

data "tailscale_devices" "oci_vpn_egress" {
  filter {
    name   = "hostname"
    values = ["oci-vpn-egress"]
  }
}

data "tailscale_devices" "oci_prowlarr_proxy" {
  filter {
    name   = "hostname"
    values = ["oci-prowlarr-proxy"]
  }
}

data "tailscale_devices" "oci_prowlarr" {
  filter {
    name   = "hostname"
    values = ["oci-prowlarr"]
  }
}

locals {
  kamaji_oci_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.kamaji_oci.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_metrics_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_metrics.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_zot_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_zot.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_edge.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_vpn_egress_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_vpn_egress.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_prowlarr_proxy_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_prowlarr_proxy.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )

  oci_prowlarr_tailscale_ipv6 = try(
    [
      for addr in data.tailscale_devices.oci_prowlarr.devices[0].addresses :
      addr if strcontains(addr, ":")
    ][0],
    ""
  )
}

resource "vault_kv_secret_v2" "kamaji_oci_tailscale" {
  mount = "infra"
  name  = "kubernetes/kube-platform/kamaji-oci-tailscale"
  data_json = jsonencode({
    auth_key                          = tailscale_tailnet_key.kamaji_oci_proxy.key
    oci_metrics_auth_key              = tailscale_tailnet_key.oci_metrics_proxy.key
    oci_zot_auth_key                  = tailscale_tailnet_key.oci_zot_proxy.key
    oci_edge_auth_key                 = tailscale_tailnet_key.oci_edge_proxy.key
    oci_vpn_egress_auth_key           = tailscale_tailnet_key.oci_vpn_egress_proxy.key
    oci_prowlarr_proxy_auth_key       = tailscale_tailnet_key.oci_prowlarr_proxy.key
    oci_prowlarr_auth_key             = tailscale_tailnet_key.oci_prowlarr.key
    tailnet_dns_name                  = data.sops_file.tailscale.data["tailnet_dns_name"]
    tailscale_ipv6                    = local.kamaji_oci_tailscale_ipv6
    oci_metrics_tailscale_ipv6        = local.oci_metrics_tailscale_ipv6
    oci_zot_tailscale_ipv6            = local.oci_zot_tailscale_ipv6
    oci_tailscale_ipv6                = local.oci_tailscale_ipv6
    oci_vpn_egress_tailscale_ipv6     = local.oci_vpn_egress_tailscale_ipv6
    oci_prowlarr_proxy_tailscale_ipv6 = local.oci_prowlarr_proxy_tailscale_ipv6
    oci_prowlarr_tailscale_ipv6       = local.oci_prowlarr_tailscale_ipv6
  })
}

resource "vault_kv_secret_v2" "kube_oci_tailscale" {
  mount = "infra"
  name  = "kubernetes/kube-oci/tailscale"
  data_json = jsonencode({
    worker_00_auth_key = tailscale_tailnet_key.kube_oci_workers["00"].key
    worker_01_auth_key = tailscale_tailnet_key.kube_oci_workers["01"].key
    tailnet_dns_name   = data.sops_file.tailscale.data["tailnet_dns_name"]
  })
}

resource "vault_kv_secret_v2" "homelab_routers_tailscale" {
  mount = "infra"
  name  = "tailscale/homelab-routers"
  data_json = jsonencode({
    tailscale_00_auth_key = tailscale_tailnet_key.homelab_routers["00"].key
    tailscale_01_auth_key = tailscale_tailnet_key.homelab_routers["01"].key
  })
}
