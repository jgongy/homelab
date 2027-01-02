locals {
  public_dns_records = {
    apps_wildcard_a = {
      subdomain = "*.apps"
      type      = "A"
      content   = local.apps_nlb_public_ipv4
      notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci apps-nlb IPv4."
    }
    apps_wildcard_aaaa = {
      subdomain = "*.apps"
      type      = "AAAA"
      content   = local.apps_nlb_public_ipv6
      notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci apps-nlb IPv6."
    }
    authentik_auth_a = {
      subdomain = "authentik.auth"
      type      = "A"
      content   = local.apps_nlb_public_ipv4
      notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for Authentik public edge IPv4."
    }
    authentik_auth_aaaa = {
      subdomain = "authentik.auth"
      type      = "AAAA"
      content   = local.apps_nlb_public_ipv6
      notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for Authentik public edge IPv6."
    }
    # TODO: A-only wildcard for games-nlb while Palworld is IPv4-only; add AAAA once IPv6-capable games join.
    games_wildcard_a = {
      subdomain = "*.games"
      type      = "A"
      content   = local.games_nlb_public_ipv4
      notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci games-nlb IPv4."
    }
  }
}

moved {
  from = porkbun_dns_record.apps_wildcard_a
  to   = porkbun_dns_record.this["apps_wildcard_a"]
}

moved {
  from = porkbun_dns_record.apps_wildcard_aaaa
  to   = porkbun_dns_record.this["apps_wildcard_aaaa"]
}

moved {
  from = porkbun_dns_record.authentik_auth_a
  to   = porkbun_dns_record.this["authentik_auth_a"]
}

moved {
  from = porkbun_dns_record.authentik_auth_aaaa
  to   = porkbun_dns_record.this["authentik_auth_aaaa"]
}

moved {
  from = porkbun_dns_record.games_wildcard_a
  to   = porkbun_dns_record.this["games_wildcard_a"]
}

resource "porkbun_dns_record" "this" {
  for_each = local.public_dns_records

  domain    = var.public_domain
  subdomain = each.value.subdomain
  type      = each.value.type
  content   = each.value.content
  notes     = each.value.notes
}
