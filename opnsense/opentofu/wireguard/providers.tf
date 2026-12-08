terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "opnsense/wireguard/terraform.tfstate"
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
    opnsense = {
      source  = "browningluke/opnsense"
      version = "~> 0.26"
    }
  }
}

provider "sops" {}

data "sops_file" "cluster_approle" {
  source_file = "${path.module}/../../../openbao/secrets/cluster_approle.sops.yaml"
}

provider "vault" {
  address = "https://openbao.internal.jackie.gg"

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.cluster_approle.data["role_id"]
      secret_id = data.sops_file.cluster_approle.data["secret_id"]
    }
  }
}

ephemeral "vault_kv_secret_v2" "opnsense_iac_wireguard" {
  mount = "infra"
  name  = "opnsense/iac-wireguard"
}

data "vault_kv_secret_v2" "opnsense_wireguard" {
  mount = "infra"
  name  = "opnsense/wireguard"
}

provider "opnsense" {
  uri            = "https://router.internal.jackie.gg"
  api_key        = ephemeral.vault_kv_secret_v2.opnsense_iac_wireguard.data["api_key"]
  api_secret     = ephemeral.vault_kv_secret_v2.opnsense_iac_wireguard.data["api_secret"]
  allow_insecure = false
}
