output "cluster_admin_entity_id" {
  description = "Identity entity ID for the cluster admin user."
  value       = vault_identity_entity.cluster_admin.id
}

output "cluster_totp_method_id" {
  description = "TOTP MFA method ID configured on the OpenBao cluster."
  value       = vault_identity_mfa_totp.cluster_totp.method_id
}

output "cluster_userpass_accessor" {
  description = "Auth mount accessor for the cluster Userpass backend."
  value       = vault_auth_backend.cluster_userpass.accessor
}

output "cert_auth_accessor" {
  description = "Auth mount accessor for the internal mTLS cert backend."
  value       = vault_auth_backend.cert.accessor
}

output "omni_oidc_issuer_url" {
  description = "OIDC issuer URL for Sidero Omni authentication against OpenBao."
  value       = vault_identity_oidc_provider.homelab.issuer
}

output "omni_oidc_client_id" {
  description = "OIDC client ID for Sidero Omni."
  value       = vault_identity_oidc_client.omni.client_id
}

output "omni_oidc_client_secret" {
  description = "OIDC client secret for Sidero Omni."
  value       = vault_identity_oidc_client.omni.client_secret
  sensitive   = true
}

output "omni_sa_approle_role_ids" {
  description = "Scoped OpenBao AppRole role IDs for Omni automation service accounts."
  value       = { for name, role in vault_approle_auth_backend_role.omni_sa : name => role.role_id }
}

output "pki_mtls_enroll_role_id" {
  description = "Scoped OpenBao AppRole role ID for initial mTLS client certificate enrollment."
  value       = vault_approle_auth_backend_role.pki_mtls_enroll.role_id
}

output "tailscale_config_writer_role_id" {
  description = "Scoped OpenBao AppRole role ID for tailscale/configuration OpenTofu."
  value       = vault_approle_auth_backend_role.tailscale_config_writer.role_id
}

output "mikrotik_iac_reader_role_id" {
  description = "Scoped OpenBao AppRole role ID for mikrotik/opentofu."
  value       = vault_approle_auth_backend_role.mikrotik_iac_reader.role_id
}

output "oci_kube_oci_reader_role_id" {
  description = "Scoped OpenBao AppRole role ID for oci/opentofu/kube-oci."
  value       = vault_approle_auth_backend_role.oci_kube_oci_reader.role_id
}
