variable "incus_config_dir" {
  description = "Optional override for the local Incus client configuration directory (empty uses OS default)."
  type        = string
  default     = ""
}

variable "incus_default_remote" {
  description = "Default Incus remote used when creating instances and volumes."
  type        = string
  default     = "beelink-eq14-01"
}

variable "vyos_image_alias" {
  description = "Incus VM image alias for the custom cloud-init VyOS Rolling build."
  type        = string
  default     = "vyos-rolling-cloud-init"
}

variable "vyos_admin_ssh_public_key_file" {
  description = "Path to the administrator SSH public key provisioned on initial boot via cloud-init."
  type        = string
  default     = "~/.ssh/id_rsa.pub"
}
