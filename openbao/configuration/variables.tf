variable "cluster_address" {
  description = "Primary HAProxy URL for the OpenBao cluster."
  type        = string
  default     = "https://openbao.internal.jackie.gg"
}

variable "operator_address" {
  description = "Primary HAProxy URL for the standalone OpenBao operator node."
  type        = string
  default     = "https://operator.openbao.internal.jackie.gg"
}

variable "secrets_dir" {
  description = "Directory containing SOPS-encrypted Day-0 bootstrap AppRole credentials."
  type        = string
  default     = "../secrets"
}

variable "admin_username" {
  description = "Human admin username for the Userpass auth backend."
  type        = string
  default     = "admin"
}

variable "enable_userpass_mfa" {
  description = "Enable TOTP MFA login enforcement on the cluster Userpass auth backend; force to false if bootstrapping to allow enrollment of the authenticator."
  type        = bool
  default     = true
}
