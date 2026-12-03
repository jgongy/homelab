terraform {
  required_version = ">= 1.11.0"
  required_providers {
    proxmox = {
      source  = "bpg/proxmox"
      version = ">= 0.99.0"
    }
    sops = {
      source  = "carlpett/sops"
      version = "~> 1.4"
    }
  }
}

provider "sops" {}

data "sops_file" "proxmox" {
  source_file = "${path.module}/../../../opentofu/proxmox.sops.yaml"
}

provider "proxmox" {
  endpoint  = data.sops_file.proxmox.data["endpoint"]
  api_token = data.sops_file.proxmox.data["api_token"]
  insecure  = tobool(data.sops_file.proxmox.data["insecure"])
}
