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

output "pki_roles" {
  description = "PKI issuance roles configured on the OpenBao cluster."
  value = [
    vault_pki_secret_backend_role.openbao_self.name,
    vault_pki_secret_backend_role.cert_manager.name,
  ]
}
