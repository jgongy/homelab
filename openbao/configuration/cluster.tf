# Cluster policies.
resource "vault_policy" "cluster_admin" {
  name   = "admin"
  policy = file("${path.module}/../configs/policies/cluster-admin.hcl")
}

# Human admin auth via Userpass + Identity group + TOTP MFA.
resource "vault_auth_backend" "cluster_userpass" {
  type        = "userpass"
  description = "Human admin login backend."
}

resource "vault_generic_endpoint" "cluster_admin_user" {
  depends_on = [vault_auth_backend.cluster_userpass]

  path                 = "auth/${vault_auth_backend.cluster_userpass.path}/users/${var.admin_username}"
  ignore_absent_fields = true

  data_json = jsonencode({
    password = data.sops_file.openbao.data["cluster_admin_password"]
  })
}

resource "vault_identity_entity" "cluster_admin" {
  name     = var.admin_username
  policies = []
}

resource "vault_identity_entity_alias" "cluster_admin_userpass" {
  name           = var.admin_username
  mount_accessor = vault_auth_backend.cluster_userpass.accessor
  canonical_id   = vault_identity_entity.cluster_admin.id
}

resource "vault_identity_group" "cluster_admins" {
  name              = "admins"
  type              = "internal"
  policies          = [vault_policy.cluster_admin.name]
  member_entity_ids = [vault_identity_entity.cluster_admin.id]
}

resource "vault_identity_mfa_totp" "cluster_totp" {
  issuer                  = "OpenBao Homelab"
  algorithm               = "SHA1"
  digits                  = 6
  period                  = 30
  key_size                = 20
  max_validation_attempts = 5
  skew                    = 1
}

resource "vault_identity_mfa_login_enforcement" "cluster_userpass_totp" {
  count = var.enable_userpass_mfa ? 1 : 0

  name                  = "enforce-userpass-totp"
  mfa_method_ids        = [vault_identity_mfa_totp.cluster_totp.method_id]
  auth_method_accessors = [vault_auth_backend.cluster_userpass.accessor]
}

# Rate limit Userpass login attempts to mitigate brute-force attacks on passwords and TOTP.
resource "vault_quota_rate_limit" "cluster_userpass_login" {
  name     = "userpass-login"
  path     = "auth/${vault_auth_backend.cluster_userpass.path}/login"
  rate     = 0.5
  interval = 60
}

# KV v2 secrets engines separated by Kubernetes trust zone.
resource "vault_mount" "kube_dmz" {
  path        = "kube-dmz"
  type        = "kv"
  description = "KV v2 secrets engine for DMZ Kubernetes workloads."

  options = {
    version = "2"
  }
}

resource "vault_mount" "kube_internal" {
  path        = "kube-internal"
  type        = "kv"
  description = "KV v2 secrets engine for internal LAN Kubernetes workloads."

  options = {
    version = "2"
  }
}

# PKI intermediate CA mount and issuance roles.
resource "vault_mount" "cluster_pki" {
  path                  = "pki"
  type                  = "pki"
  description           = "Internal intermediate certificate authority"
  max_lease_ttl_seconds = 94608000
}

resource "vault_pki_secret_backend_config_urls" "cluster_pki" {
  backend                 = vault_mount.cluster_pki.path
  issuing_certificates    = ["${var.cluster_address}/v1/pki/ca"]
  crl_distribution_points = ["${var.cluster_address}/v1/pki/crl"]
}

resource "vault_pki_secret_backend_crl_config" "cluster_pki" {
  backend      = vault_mount.cluster_pki.path
  expiry       = "72h"
  auto_rebuild = true
}

resource "vault_pki_secret_backend_role" "openbao_self" {
  backend            = vault_mount.cluster_pki.path
  name               = "openbao-self"
  allowed_domains    = ["openbao.internal.jackie.gg"]
  allow_subdomains   = true
  allow_bare_domains = true
  max_ttl            = "7776000"
  ttl                = "2592000"
  key_type           = "ec"
  key_bits           = 256
  country            = ["US"]
  province           = ["NY"]
  locality           = ["NY"]
  organization       = ["Homelab"]
  ou                 = ["Homelab CA"]
}

resource "vault_pki_secret_backend_role" "cert_manager" {
  backend            = vault_mount.cluster_pki.path
  name               = "cert-manager"
  allowed_domains    = ["internal.jackie.gg"]
  allow_subdomains   = true
  allow_bare_domains = true
  max_ttl            = "7776000"
  ttl                = "2592000"
  key_type           = "ec"
  key_bits           = 256
  country            = ["US"]
  province           = ["NY"]
  locality           = ["NY"]
  organization       = ["Homelab"]
  ou                 = ["Homelab CA"]
}
