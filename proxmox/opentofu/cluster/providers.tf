terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "proxmox/cluster/terraform.tfstate"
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
    proxmox = {
      source  = "bpg/proxmox"
      version = ">= 0.99.0"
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

ephemeral "vault_kv_secret_v2" "proxmox_iac_cluster" {
  mount = "infra"
  name  = "proxmox/iac-cluster"
}

provider "proxmox" {
  endpoint  = ephemeral.vault_kv_secret_v2.proxmox_iac_cluster.data["endpoint"]
  api_token = ephemeral.vault_kv_secret_v2.proxmox_iac_cluster.data["api_token"]
  insecure  = tobool(ephemeral.vault_kv_secret_v2.proxmox_iac_cluster.data["insecure"])
}
