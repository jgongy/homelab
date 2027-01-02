output "cert_auth_accessor" {
  description = "Auth mount accessor for the internal mTLS cert backend."
  value       = vault_auth_backend.cert.accessor
}

output "omni_sa_approle_role_ids" {
  description = "Scoped OpenBao AppRole role IDs for Omni automation service accounts."
  value       = { for name, role in vault_approle_auth_backend_role.omni_sa : name => role.role_id }
}

output "pki_mtls_enroll_role_id" {
  description = "Scoped OpenBao AppRole role ID for initial mTLS client certificate enrollment."
  value       = vault_approle_auth_backend_role.admin_scoped["pki_mtls_enroll"].role_id
}

output "tailscale_config_writer_role_id" {
  description = "Scoped OpenBao AppRole role ID for tailscale/configuration OpenTofu."
  value       = vault_approle_auth_backend_role.admin_scoped["tailscale_config_writer"].role_id
}

output "mikrotik_iac_reader_role_id" {
  description = "Scoped OpenBao AppRole role ID for mikrotik/opentofu."
  value       = vault_approle_auth_backend_role.admin_scoped["mikrotik_iac_reader"].role_id
}

output "oci_kube_oci_reader_role_id" {
  description = "Scoped OpenBao AppRole role ID for oci/opentofu/kube-oci."
  value       = vault_approle_auth_backend_role.admin_scoped["oci_kube_oci_reader"].role_id
}
