variable "talos_version" {
  type        = string
  default     = "v1.14.8"
  description = "Talos Linux version for CAPMOX NoCloud worker templates."
}

variable "talos_schematic" {
  type        = string
  default     = "eaa2c067a0e684bd522d412ec7662da954df92d47f806db351fcb4053a474e92"
  description = "Talos Image Factory schematic ID including siderolabs/qemu-guest-agent and siderolabs/binfmt-misc."
}

variable "talos_qcow2_sha512" {
  type        = string
  default     = "2290ffeab82b2087c5a474090956ee3cb732362a0999b67a739f96128206c01a36b2b1fced1dce758e143966ad593287ff04fba8eaab83cba8cbbaafb08931b2"
  description = "SHA-512 checksum of the pinned Talos Image Factory nocloud-amd64.qcow2 artifact."
}

variable "template_nodes" {
  type = map(number)
  default = {
    "hp-prodesk-600-1" = 9101
    "hp-prodesk-600-2" = 9102
    "hp-prodesk-600-3" = 9103
  }
  description = "Map of Proxmox host name to standard Talos NoCloud VM template ID for local ZFS cloning."
}

variable "talos_igpu_schematic" {
  type        = string
  default     = "00d5135f908f0a68537b88b79d0cb7d3b8eba8ce50d36d7a4e7a8e34ca60b3c4"
  description = "Talos Image Factory schematic ID including qemu-guest-agent, binfmt-misc, i915, intel-ucode, and mei."
}

variable "talos_igpu_qcow2_sha512" {
  type        = string
  default     = "0f372c0742054f46ee10b5a6f538d81ba7fd5b295bb5d661cc438bd5f1e094a9493f0bdce59d85bd0570a3943914f7b5685d4c1c387e9a7a346b386b2afc7909"
  description = "SHA-512 checksum of the pinned iGPU-enabled Talos Image Factory nocloud-amd64.qcow2 artifact."
}

variable "igpu_template_nodes" {
  type = map(number)
  default = {
    "hp-prodesk-600-1" = 9111
    "hp-prodesk-600-2" = 9112
    "hp-prodesk-600-3" = 9113
  }
  description = "Map of Proxmox host name to Intel HD 630 iGPU-enabled Talos NoCloud VM template ID for local ZFS cloning."
}
