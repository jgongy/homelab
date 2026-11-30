variable "talos_cluster_config" {
  description = "Cluster configuration"
  type = object({
    name            = string
    gateway         = string
    service_subnet  = string
    pod_cidr_subnet = string
    talos_version   = string
    k8s_version     = string
    proxmox_cluster = string
    extra_manifests = optional(list(string))
  })
}