# Authentik OIDC client credentials stored in OpenBao KV for kube-platform ESO, Omni, and CertMate, plus optional OIDC auth backend for OpenBao itself.
resource "random_password" "infra_oidc_client_secret" {
  for_each = var.authentik_infra_oidc_clients

  length  = 48
  special = false
}

resource "vault_kv_secret_v2" "infra_oidc" {
  for_each = var.authentik_infra_oidc_clients

  mount = vault_mount.kv["infra"].path
  name  = "${each.key}/oidc"
  data_json = jsonencode({
    client_id     = each.value
    client_secret = random_password.infra_oidc_client_secret[each.key].result
  })
}

resource "vault_identity_group" "authentik_admins" {
  name     = "developer"
  type     = "external"
  policies = [vault_policy.cluster_admin.name]
}

resource "vault_jwt_auth_backend" "authentik" {
  count = var.enable_authentik_oidc ? 1 : 0

  path               = "oidc"
  type               = "oidc"
  description        = "Authentik OIDC authentication backend for human administrators."
  oidc_discovery_url = var.authentik_oidc_discovery_url
  oidc_client_id     = var.authentik_infra_oidc_clients["openbao"]
  oidc_client_secret = random_password.infra_oidc_client_secret["openbao"].result
  default_role       = "developer"

  tune {
    default_lease_ttl  = "1h"
    max_lease_ttl      = "8h"
    listing_visibility = "unauth"
  }
}

resource "vault_jwt_auth_backend_role" "authentik_admin" {
  count = var.enable_authentik_oidc ? 1 : 0

  backend      = vault_jwt_auth_backend.authentik[0].path
  role_name    = "developer"
  role_type    = "oidc"
  user_claim   = "preferred_username"
  groups_claim = "groups"
  oidc_scopes  = ["openid", "profile", "email", "groups"]
  bound_claims = {
    groups = "developer"
  }
  allowed_redirect_uris = [
    "${var.cluster_address}/ui/vault/auth/oidc/oidc/callback",
    "http://localhost:8250/oidc/callback",
  ]
  token_policies = [] # Permissions come from the Authentik external group, not the OIDC role.
  token_ttl      = 3600
  token_max_ttl  = 28800
}

resource "vault_identity_group_alias" "authentik_admins" {
  count = var.enable_authentik_oidc ? 1 : 0

  name           = "developer"
  mount_accessor = vault_jwt_auth_backend.authentik[0].accessor
  canonical_id   = vault_identity_group.authentik_admins.id
}
