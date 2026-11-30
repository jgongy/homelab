# Built-in OIDC Identity Provider for homelab infrastructure and Kubernetes tooling.
resource "vault_identity_oidc_key" "homelab" {
  name             = "homelab"
  algorithm        = "RS256"
  rotation_period  = 86400
  verification_ttl = 86400

  lifecycle {
    ignore_changes = [allowed_client_ids]
  }
}

resource "vault_identity_oidc_scope" "profile" {
  name        = "profile"
  description = "Standard OIDC profile claims mapped from OpenBao entity."
  template    = <<-EOT
    {
      "name": {{identity.entity.name}},
      "preferred_username": {{identity.entity.name}}
    }
  EOT
}

resource "vault_identity_oidc_scope" "email" {
  name        = "email"
  description = "Standard OIDC email claim mapped from OpenBao entity."
  template    = <<-EOT
    {
      "email": {{identity.entity.metadata.email}},
      "email_verified": true
    }
  EOT
}

resource "vault_identity_oidc_scope" "groups" {
  name        = "groups"
  description = "OpenBao identity group memberships."
  template    = <<-EOT
    {
      "groups": {{identity.entity.groups.names}}
    }
  EOT
}

resource "vault_identity_oidc_assignment" "admins" {
  name      = "admins"
  group_ids = [vault_identity_group.cluster_admins.id]
}

resource "vault_identity_oidc_client" "omni" {
  name             = "omni"
  key              = vault_identity_oidc_key.homelab.name
  redirect_uris    = ["https://omni.talos.internal.jackie.gg/oidc/consume"]
  assignments      = [vault_identity_oidc_assignment.admins.name]
  client_type      = "confidential"
  id_token_ttl     = 1800
  access_token_ttl = 3600
}

resource "vault_identity_oidc_key_allowed_client_id" "omni" {
  key_name          = vault_identity_oidc_key.homelab.name
  allowed_client_id = vault_identity_oidc_client.omni.client_id
}

resource "vault_identity_oidc_provider" "homelab" {
  name               = "homelab"
  https_enabled      = true
  issuer_host        = trimprefix(var.cluster_address, "https://")
  allowed_client_ids = [vault_identity_oidc_client.omni.client_id]
  scopes_supported = [
    vault_identity_oidc_scope.profile.name,
    vault_identity_oidc_scope.email.name,
    vault_identity_oidc_scope.groups.name,
  ]
}

resource "vault_kv_secret_v2" "omni_oidc" {
  mount = vault_mount.infra.path
  name  = "omni/oidc"
  data_json = jsonencode({
    client_id     = vault_identity_oidc_client.omni.client_id
    client_secret = vault_identity_oidc_client.omni.client_secret
  })
}
