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
  description = "Map of Proxmox host name to Talos NoCloud VM template ID for local ZFS cloning."
}
