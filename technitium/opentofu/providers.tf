terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "technitium/terraform.tfstate"
    use_path_style              = true
    use_lockfile                = true
    skip_region_validation      = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }

  encryption {
    state {
      enforced = true
    }

    plan {
      enforced = true
    }
  }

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
  source_file = "${path.module}/../../opentofu/proxmox.sops.yaml"
}

provider "proxmox" {
  endpoint  = data.sops_file.proxmox.data["endpoint"]
  api_token = data.sops_file.proxmox.data["api_token"]
  insecure  = tobool(data.sops_file.proxmox.data["insecure"])

  ssh {
    agent       = false
    private_key = file("~/.ssh/id_rsa")
    username    = data.sops_file.proxmox.data["username"]
  }
}
