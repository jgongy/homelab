variable "compartment_name" {
  description = "Target OCI compartment name for kube-oci resources."
  type        = string
  default     = "homelab"
}

variable "availability_domain_index" {
  description = "Index into the tenancy's Availability Domains list for Always Free A1 instances and block volume."
  type        = number
  default     = 2
}

variable "vcn_cidr" {
  description = "IPv4 CIDR block for the kube-oci VCN."
  type        = string
  default     = "10.42.0.0/16"
}

variable "workers_subnet_cidr" {
  description = "IPv4 CIDR block for the kube-oci workers subnet."
  type        = string
  default     = "10.42.1.0/24"
}

variable "talos_version" {
  description = "Talos Linux release tag."
  type        = string
  default     = "v1.14.7"
}

variable "talos_schematic_id" {
  description = "Talos Image Factory schematic ID (includes siderolabs/tailscale and console=ttyAMA0)."
  type        = string
  default     = "723466da79a2fb0e8d1e8c96804f6e4d6840b141d9cf3d029384c53472ac9c13"
}

variable "talos_vmdk_path" {
  description = "Local path to the prepared streamOptimized VMDK image."
  type        = string
  default     = "~/.cache/homelab/talos-oci/talos-v1.14.7-723466da-oracle-arm64.vmdk"
}

variable "kubernetes_version" {
  description = "Kubernetes kubelet version for kube-oci workers."
  type        = string
  default     = "v1.37.3"
}

variable "cluster_name" {
  description = "Kubernetes cluster name registered with Kamaji."
  type        = string
  default     = "kube-oci"
}

variable "pod_cidr" {
  description = "Single-stack IPv6 pod CIDR configured on kube-oci."
  type        = string
  default     = "fd00:10:128::/48"
}

variable "service_cidr" {
  description = "Single-stack IPv6 service CIDR configured on kube-oci."
  type        = string
  default     = "fd00:10:160::/112"
}

variable "worker_00_data_volume_gb" {
  description = "Size in GB for the persistent oci-data block volume attached to worker-00."
  type        = number
  default     = 100
}
