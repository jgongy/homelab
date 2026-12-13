terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "mikrotik/terraform.tfstate"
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
    vault = {
      source  = "hashicorp/vault"
      version = "~> 5.0"
    }
    routeros = {
      source  = "terraform-routeros/routeros"
      version = ">= 1.70.0"
    }
  }
}

provider "sops" {}

data "sops_file" "mikrotik_iac_approle" {
  source_file = "${path.module}/../../openbao/secrets/mikrotik_iac_approle.sops.yaml"
}

provider "vault" {
  address          = "https://openbao.internal.jackie.gg"
  skip_child_token = true

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.mikrotik_iac_approle.data["role_id"]
      secret_id = data.sops_file.mikrotik_iac_approle.data["secret_id"]
    }
  }
}

ephemeral "vault_kv_secret_v2" "mikrotik_iac" {
  mount = "infra"
  name  = "mikrotik/iac"
}

provider "routeros" {
  hosturl        = "https://crs304.switches.internal.jackie.gg"
  ca_certificate = "${path.module}/../../ca-cert/root/ca.crt"
  username       = ephemeral.vault_kv_secret_v2.mikrotik_iac.data["username"]
  password       = ephemeral.vault_kv_secret_v2.mikrotik_iac.data["password"]
}
