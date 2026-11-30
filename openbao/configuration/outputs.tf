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
