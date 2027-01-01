# Authentik OIDC client credentials stored in OpenBao KV for kube-platform ESO and Omni, plus optional OIDC auth backend for OpenBao itself.
resource "random_password" "openbao_oidc_client_secret" {
  length  = 48
  special = false
}

resource "random_password" "omni_oidc_client_secret" {
  length  = 48
  special = false
}

resource "vault_kv_secret_v2" "openbao_oidc" {
  mount = vault_mount.infra.path
  name  = "openbao/oidc"
  data_json = jsonencode({
    client_id     = var.authentik_openbao_oidc_client_id
    client_secret = random_password.openbao_oidc_client_secret.result
  })
}

resource "vault_kv_secret_v2" "omni_oidc" {
  mount = vault_mount.infra.path
  name  = "omni/oidc"
  data_json = jsonencode({
    client_id     = var.authentik_omni_oidc_client_id
    client_secret = random_password.omni_oidc_client_secret.result
  })
}

resource "vault_identity_group" "authentik_admins" {
  name     = "admin"
  type     = "external"
  policies = [vault_policy.cluster_admin.name]
}

resource "vault_jwt_auth_backend" "authentik" {
  count = var.enable_authentik_oidc ? 1 : 0

  path               = "oidc"
  type               = "oidc"
  description        = "Authentik OIDC authentication backend for human administrators."
  oidc_discovery_url = var.authentik_oidc_discovery_url
  oidc_client_id     = var.authentik_openbao_oidc_client_id
  oidc_client_secret = random_password.openbao_oidc_client_secret.result
  default_role       = "admin"

  tune {
    default_lease_ttl  = "1h"
    max_lease_ttl      = "8h"
    listing_visibility = "unauth"
  }
}

resource "vault_jwt_auth_backend_role" "authentik_admin" {
  count = var.enable_authentik_oidc ? 1 : 0

  backend      = vault_jwt_auth_backend.authentik[0].path
  role_name    = "admin"
  role_type    = "oidc"
  user_claim   = "preferred_username"
  groups_claim = "groups"
  oidc_scopes  = ["openid", "profile", "email", "groups"]
  bound_claims = {
    groups = "admin"
  }
  allowed_redirect_uris = [
    "${var.cluster_address}/ui/vault/auth/oidc/oidc/callback",
    "http://localhost:8250/oidc/callback",
  ]
  token_policies = []
  token_ttl      = 3600
  token_max_ttl  = 28800
}

resource "vault_identity_group_alias" "authentik_admins" {
  count = var.enable_authentik_oidc ? 1 : 0

  name           = "admin"
  mount_accessor = vault_jwt_auth_backend.authentik[0].accessor
  canonical_id   = vault_identity_group.authentik_admins.id
}
