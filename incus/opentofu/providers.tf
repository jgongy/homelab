terraform {
  required_version = "1.13.14"

  backend "s3" {
    key                         = "incus/terraform.tfstate"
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
    incus = {
      source  = "lxc/incus"
      version = "1.2.1"
    }
    sops = {
      source  = "carlpett/sops"
      version = "1.4.1"
    }
  }
}

provider "sops" {}

provider "incus" {
  config_dir     = var.incus_config_dir != "" ? var.incus_config_dir : null
  default_remote = var.incus_default_remote

  remote {
    name    = "control"
    address = var.incus_control_address
  }

  remote {
    name    = "compute"
    address = var.incus_compute_address
  }

  remote {
    name     = "images"
    address  = "https://images.linuxcontainers.org"
    protocol = "simplestreams"
    public   = true
  }
}

locals {
  admin_ssh_public_key = trimspace(file(pathexpand(var.admin_ssh_public_key_file)))
}
