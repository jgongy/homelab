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

variable "nlb_subnet_cidr" {
  description = "IPv4 CIDR block for the dedicated public NLB subnet."
  type        = string
  default     = "10.42.0.0/24"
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

# TODO(ipv4-dual-stack): Set false and remove IPv4 variables once all kube-oci workloads support IPv6-only.
variable "enable_dual_stack_ipv4" {
  description = "Enable secondary IPv4 pod, service, and node subnets on kube-oci for IPv4-only workloads."
  type        = bool
  default     = true
}

variable "pod_cidr" {
  description = "Primary IPv6 pod CIDR for IPv6-primary dual-stack kube-oci."
  type        = string
  default     = "fd00:10:128::/48"
}

# TODO(ipv4-dual-stack): Secondary IPv4 pod CIDR; remove once all kube-oci workloads support IPv6-only.
variable "pod_cidr_v4" {
  description = "Secondary IPv4 pod CIDR for IPv6-primary dual-stack kube-oci."
  type        = string
  default     = "10.244.0.0/16"
}

variable "service_cidr" {
  description = "Primary IPv6 service CIDR for IPv6-primary dual-stack kube-oci."
  type        = string
  default     = "fd00:10:160::/112"
}

# TODO(ipv4-dual-stack): Secondary IPv4 service CIDR; remove once all kube-oci workloads support IPv6-only.
variable "service_cidr_v4" {
  description = "Secondary IPv4 service CIDR for IPv6-primary dual-stack kube-oci."
  type        = string
  default     = "10.96.0.0/16"
}

variable "worker_00_data_volume_gb" {
  description = "Size in GB for the persistent oci-data block volume attached to worker-00."
  type        = number
  default     = 100
}

variable "public_domain" {
  description = "Root DNS zone managed in Porkbun for public kube-oci ingress."
  type        = string
  default     = "jackie.gg"
}

variable "apps_http_nodeport" {
  description = "Worker NodePort for Envoy Gateway HTTP listener."
  type        = number
  default     = 30080
}

variable "apps_https_nodeport" {
  description = "Worker NodePort for Envoy Gateway HTTPS listener."
  type        = number
  default     = 30443
}

# TODO(ipv4-dual-stack): Palworld UDP port and NodePorts; remove IPv4-only game rules once IPv6 is supported.
variable "palworld_public_port" {
  description = "Public UDP port exposed on games-nlb for Palworld."
  type        = number
  default     = 8211
}

variable "palworld_nodeport_udp" {
  description = "Worker NodePort for Palworld UDP game traffic (externalTrafficPolicy: Local on worker-00)."
  type        = number
  default     = 30211
}

variable "palworld_health_nodeport_tcp" {
  description = "Worker NodePort for games-nlb internal TCP health probe (never exposed to the internet)."
  type        = number
  default     = 30212
}
