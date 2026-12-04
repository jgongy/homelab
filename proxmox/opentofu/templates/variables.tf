variable "talos_version" {
  type        = string
  default     = "v1.14.7"
  description = "Talos Linux version for CAPMOX NoCloud worker templates."
}

variable "talos_schematic" {
  type        = string
  default     = "ce4c980550dd2ab1b17bbf2b08801c7eb59418eafe8f279833297925d67c7515"
  description = "Talos Image Factory schematic ID including siderolabs/qemu-guest-agent."
}

variable "talos_qcow2_sha512" {
  type        = string
  default     = "98dc081f4beae883d6af8abc25734fc064a20b640ded22299e56bd9d1825cd216432c491e813d4165fbc53d7924f988a845d5313578760cf3de6ee621c766527"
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
