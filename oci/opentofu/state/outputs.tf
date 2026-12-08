output "namespace" {
  description = "OCI Object Storage namespace."
  value       = data.oci_objectstorage_namespace.this.namespace
  sensitive   = true
}

output "region" {
  description = "OCI region hosting the OpenTofu state bucket."
  value       = local.region
  sensitive   = true
}

output "bucket" {
  description = "OCI Object Storage bucket name for OpenTofu state."
  value       = oci_objectstorage_bucket.tofu_state.name
}

output "compartment_id" {
  description = "OCID of the homelab OCI compartment."
  value       = oci_identity_compartment.homelab.id
}

output "access_key_id" {
  description = "S3 compatibility access key ID for the tofu-state service user."
  value       = oci_identity_domains_customer_secret_key.tofu_state.access_key
  sensitive   = true
}

output "secret_access_key" {
  description = "S3 compatibility secret access key for the tofu-state service user."
  value       = oci_identity_domains_customer_secret_key.tofu_state.secret_key
  sensitive   = true
}
