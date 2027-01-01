terraform {
  required_version = "1.13.14"

  backend "s3" {
    key                         = "tailscale/terraform.tfstate"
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
    vault = {
      source  = "hashicorp/vault"
      version = "5.14.0"
    }
  }
}

provider "sops" {}

# Decrypt SOPS-encrypted AppRole credentials via SOPS hybrid PQ age.
data "sops_file" "tailscale_config_approle" {
  source_file = "${path.module}/../../openbao/secrets/tailscale_config_approle.sops.yaml"
}

provider "incus" {
  default_remote = "control"

  remote {
    name    = "control"
    address = var.incus_control_address
  }

  remote {
    name     = "ghcr"
    address  = "https://ghcr.io"
    protocol = "oci"
    public   = true
  }
}

provider "vault" {
  address          = "https://openbao.internal.jackie.gg"
  skip_child_token = true

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.tailscale_config_approle.data["role_id"]
      secret_id = data.sops_file.tailscale_config_approle.data["secret_id"]
    }
  }
}
