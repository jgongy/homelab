resource "porkbun_dns_record" "apps_wildcard_a" {
  domain    = var.public_domain
  subdomain = "*.apps"
  type      = "A"
  content   = local.apps_nlb_public_ipv4
  ttl       = 600
  notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci apps-nlb IPv4."
}

resource "porkbun_dns_record" "apps_wildcard_aaaa" {
  domain    = var.public_domain
  subdomain = "*.apps"
  type      = "AAAA"
  content   = local.apps_nlb_public_ipv6
  ttl       = 600
  notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci apps-nlb IPv6."
}

resource "porkbun_dns_record" "authentik_auth_a" {
  domain    = var.public_domain
  subdomain = "authentik.auth"
  type      = "A"
  content   = local.apps_nlb_public_ipv4
  ttl       = 600
  notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for Authentik public edge IPv4."
}

resource "porkbun_dns_record" "authentik_auth_aaaa" {
  domain    = var.public_domain
  subdomain = "authentik.auth"
  type      = "AAAA"
  content   = local.apps_nlb_public_ipv6
  ttl       = 600
  notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for Authentik public edge IPv6."
}

# TODO(ipv4-dual-stack): A-only wildcard for games-nlb while Palworld is IPv4-only; add AAAA once IPv6-capable games join.
resource "porkbun_dns_record" "games_wildcard_a" {
  domain    = var.public_domain
  subdomain = "*.games"
  type      = "A"
  content   = local.games_nlb_public_ipv4
  ttl       = 600
  notes     = "Managed by OpenTofu (oci/opentofu/kube-oci) for kube-oci games-nlb IPv4."
}
