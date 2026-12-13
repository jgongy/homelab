output "vcn_id" {
  description = "OCID of the kube-oci VCN."
  value       = oci_core_vcn.kube_oci.id
}

output "workers_subnet_id" {
  description = "OCID of the kube-oci workers subnet."
  value       = oci_core_subnet.workers.id
}

output "workers_subnet_ipv6_cidr" {
  description = "IPv6 /64 prefix assigned to the kube-oci workers subnet."
  value       = oci_core_subnet.workers.ipv6cidr_block
}

output "workers_nsg_id" {
  description = "OCID of the workers Network Security Group."
  value       = oci_core_network_security_group.workers.id
}

output "talos_image_id" {
  description = "OCID of the imported Talos ARM64 custom image."
  value       = oci_core_image.talos_arm64.id
}

output "availability_domain" {
  description = "Availability Domain hosting the kube-oci workers and data volume."
  value       = local.availability_domain
}

output "worker_00_data_volume_id" {
  description = "OCID of the persistent 100 GB oci-data block volume attached to worker-00."
  value       = oci_core_volume.worker_00_data.id
}

output "workers" {
  description = "Non-sensitive network and compute metadata for kube-oci workers."
  value = {
    for key, inst in oci_core_instance.workers : key => {
      id                  = inst.id
      display_name        = inst.display_name
      availability_domain = inst.availability_domain
      private_ip          = inst.private_ip
      public_ip           = inst.public_ip
      public_ipv6         = try(data.oci_core_ipv6s.workers[key].ipv6s[0].ip_address, null)
    }
  }
}
