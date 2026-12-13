terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "tailscale/configuration/terraform.tfstate"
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
    sops = {
      source  = "carlpett/sops"
      version = "~> 1.4"
    }
    tailscale = {
      source  = "tailscale/tailscale"
      version = ">= 0.17.0"
    }
    vault = {
      source  = "hashicorp/vault"
      version = "~> 5.0"
    }
  }
}

provider "sops" {}

data "sops_file" "tailscale" {
  source_file = "${path.module}/tailscale.sops.yaml"
}

data "sops_file" "tailscale_config_approle" {
  source_file = "${path.module}/../../openbao/secrets/tailscale_config_approle.sops.yaml"
}

provider "tailscale" {
  oauth_client_id     = data.sops_file.tailscale.data["oauth_client_id"]
  oauth_client_secret = data.sops_file.tailscale.data["oauth_client_secret"]
  tailnet             = data.sops_file.tailscale.data["tailnet"]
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
