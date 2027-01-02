locals {
  tailscale_proxies = {
    kamaji_oci = {
      hostname    = "kamaji-oci"
      tag         = "tag:kamaji-oci"
      description = "1h key for kamaji-oci proxy"
    }
    oci_metrics = {
      hostname    = "oci-metrics"
      tag         = "tag:oci-metrics"
      description = "1h key for oci-metrics proxy"
    }
    oci_zot = {
      hostname    = "oci-zot"
      tag         = "tag:oci-zot"
      description = "1h key for oci-zot proxy"
    }
    oci_edge = {
      hostname    = "oci-edge"
      tag         = "tag:oci-edge"
      description = "1h key for oci-edge proxy"
    }
    oci_vpn_egress = {
      hostname    = "oci-vpn-egress"
      tag         = "tag:oci-vpn-egress"
      description = "1h key for oci-vpn-egress proxy"
    }
    oci_prowlarr_proxy = {
      hostname = "oci-prowlarr-proxy"
      tag      = "tag:oci-prowlarr-proxy"
      # Description retains historical "kube-dmz" text because tailscale_tailnet_key.description is ForceNew.
      description = "1h key for oci-prowlarr-proxy on kube-dmz"
    }
    oci_prowlarr = {
      hostname    = "oci-prowlarr"
      tag         = "tag:oci-prowlarr"
      description = "1h key for oci-prowlarr on kube-oci"
    }
  }

  proxy_tailscale_ipv6 = {
    for k, dev in data.tailscale_devices.proxies : k => try(
      [for addr in dev.devices[0].addresses : addr if strcontains(addr, ":")][0],
      ""
    )
  }
}

moved {
  from = tailscale_tailnet_key.kamaji_oci_proxy
  to   = tailscale_tailnet_key.proxies["kamaji_oci"]
}

moved {
  from = tailscale_tailnet_key.oci_metrics_proxy
  to   = tailscale_tailnet_key.proxies["oci_metrics"]
}

moved {
  from = tailscale_tailnet_key.oci_zot_proxy
  to   = tailscale_tailnet_key.proxies["oci_zot"]
}

moved {
  from = tailscale_tailnet_key.oci_edge_proxy
  to   = tailscale_tailnet_key.proxies["oci_edge"]
}

moved {
  from = tailscale_tailnet_key.oci_vpn_egress_proxy
  to   = tailscale_tailnet_key.proxies["oci_vpn_egress"]
}

moved {
  from = tailscale_tailnet_key.oci_prowlarr_proxy
  to   = tailscale_tailnet_key.proxies["oci_prowlarr_proxy"]
}

moved {
  from = tailscale_tailnet_key.oci_prowlarr
  to   = tailscale_tailnet_key.proxies["oci_prowlarr"]
}

resource "tailscale_tailnet_key" "proxies" {
  for_each = local.tailscale_proxies

  reusable            = false # Single-use bootstrap auth key only.
  preauthorized       = true
  tags                = [each.value.tag]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = each.value.description

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "kube_oci_workers" {
  for_each = toset(["00", "01"])

  reusable            = false # Single-use bootstrap auth key only.
  preauthorized       = true
  tags                = ["tag:kube-oci"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for kube-oci-worker-${each.key}"

  depends_on = [tailscale_acl.this]
}

resource "tailscale_tailnet_key" "homelab_routers" {
  for_each = toset(["00", "01"])

  reusable            = false # Single-use bootstrap auth key only.
  preauthorized       = true
  tags                = ["tag:homelab-router"]
  expiry              = 3600
  recreate_if_invalid = "never"
  description         = "1h key for tailscale-${each.key}"

  depends_on = [tailscale_acl.this]
}

data "tailscale_devices" "proxies" {
  for_each = local.tailscale_proxies

  filter {
    name   = "hostname"
    values = [each.value.hostname]
  }
}

resource "vault_kv_secret_v2" "kamaji_oci_tailscale" {
  mount = "infra"
  name  = "kubernetes/kube-platform/kamaji-oci-tailscale"
  data_json = jsonencode({
    auth_key                          = tailscale_tailnet_key.proxies["kamaji_oci"].key
    oci_metrics_auth_key              = tailscale_tailnet_key.proxies["oci_metrics"].key
    oci_zot_auth_key                  = tailscale_tailnet_key.proxies["oci_zot"].key
    oci_edge_auth_key                 = tailscale_tailnet_key.proxies["oci_edge"].key
    oci_vpn_egress_auth_key           = tailscale_tailnet_key.proxies["oci_vpn_egress"].key
    oci_prowlarr_proxy_auth_key       = tailscale_tailnet_key.proxies["oci_prowlarr_proxy"].key
    oci_prowlarr_auth_key             = tailscale_tailnet_key.proxies["oci_prowlarr"].key
    tailnet_dns_name                  = data.sops_file.tailscale.data["tailnet_dns_name"]
    tailscale_ipv6                    = local.proxy_tailscale_ipv6["kamaji_oci"]
    oci_metrics_tailscale_ipv6        = local.proxy_tailscale_ipv6["oci_metrics"]
    oci_zot_tailscale_ipv6            = local.proxy_tailscale_ipv6["oci_zot"]
    oci_tailscale_ipv6                = local.proxy_tailscale_ipv6["oci_edge"]
    oci_vpn_egress_tailscale_ipv6     = local.proxy_tailscale_ipv6["oci_vpn_egress"]
    oci_prowlarr_proxy_tailscale_ipv6 = local.proxy_tailscale_ipv6["oci_prowlarr_proxy"]
    oci_prowlarr_tailscale_ipv6       = local.proxy_tailscale_ipv6["oci_prowlarr"]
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
