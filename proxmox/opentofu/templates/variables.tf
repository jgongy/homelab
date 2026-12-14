variable "talos_version" {
  type        = string
  default     = "v1.14.8"
  description = "Talos Linux version for CAPMOX NoCloud worker templates."
}

variable "talos_schematic" {
  type        = string
  default     = "ce4c980550dd2ab1b17bbf2b08801c7eb59418eafe8f279833297925d67c7515"
  description = "Talos Image Factory schematic ID including siderolabs/qemu-guest-agent."
}

variable "talos_qcow2_sha512" {
  type        = string
  default     = "d71d303efc536e1c2f6539d2032972881183f479e0b413b4bb882763fcfe1981026e1f369ed6e8c64a66d35aff95cdc550271f20355fb7921e8d11addde3886a"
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
