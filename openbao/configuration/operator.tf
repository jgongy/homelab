# Operator policies.
resource "vault_policy" "operator_admin" {
  provider = vault.operator
  name     = "operator-admin"
  policy   = file("${path.module}/../configs/policies/operator-admin.hcl")
}

resource "vault_policy" "operator_autounseal" {
  provider = vault.operator
  name     = "autounseal"
  policy   = file("${path.module}/../configs/transit-autounseal-policy.hcl")
}

# Operator human admin auth via Userpass + Identity group.
resource "vault_auth_backend" "operator_userpass" {
  provider    = vault.operator
  type        = "userpass"
  description = "Human admin login backend for the operator node."
}

resource "vault_generic_endpoint" "operator_admin_user" {
  provider   = vault.operator
  depends_on = [vault_auth_backend.operator_userpass]

  path                 = "auth/${vault_auth_backend.operator_userpass.path}/users/${var.admin_username}"
  ignore_absent_fields = true

  data_json = jsonencode({
    password = data.sops_file.openbao.data["operator_admin_password"]
  })
}

resource "vault_identity_entity" "operator_admin" {
  provider = vault.operator
  name     = var.admin_username
  policies = []
}

resource "vault_identity_entity_alias" "operator_admin_userpass" {
  provider       = vault.operator
  name           = var.admin_username
  mount_accessor = vault_auth_backend.operator_userpass.accessor
  canonical_id   = vault_identity_entity.operator_admin.id
}

resource "vault_identity_group" "operator_admins" {
  provider          = vault.operator
  name              = "operator-admins"
  type              = "internal"
  policies          = [vault_policy.operator_admin.name]
  member_entity_ids = [vault_identity_entity.operator_admin.id]
}

# Rate limit Userpass login attempts on operator node.
resource "vault_quota_rate_limit" "operator_userpass_login" {
  provider = vault.operator
  name     = "operator-userpass-login"
  path     = "auth/${vault_auth_backend.operator_userpass.path}/login"
  rate     = 0.5
  interval = 60
}
