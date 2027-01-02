variable "cluster_address" {
  description = "Primary URL for the OpenBao cluster."
  type        = string
  default     = "https://openbao.internal.jackie.gg"
}

variable "operator_address" {
  description = "Primary URL for the standalone OpenBao operator node."
  type        = string
  default     = "https://operator.openbao.internal.jackie.gg"
}

variable "secrets_dir" {
  description = "Directory containing SOPS-encrypted Day-0 bootstrap AppRole credentials."
  type        = string
  default     = "../secrets"
}

variable "enable_authentik_oidc" {
  description = "Enable Authentik OIDC human login backend on the OpenBao cluster once kube-platform Authentik is reachable."
  type        = bool
  default     = true
}

variable "authentik_oidc_discovery_url" {
  description = "Authentik OIDC issuer URL for OpenBao human login."
  type        = string
  default     = "https://authentik.platform.kube.internal.jackie.gg/application/o/openbao/"
}

variable "authentik_infra_oidc_clients" {
  description = "Map of infrastructure service key (OpenBao KV prefix under infra/) to Authentik OIDC client ID."
  type        = map(string)
  default = {
    openbao    = "openbao"
    omni       = "omni"
    certmate   = "certmate"
    technitium = "technitium-lan"
  }
}
