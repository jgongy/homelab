terraform {
  required_version = ">= 1.11.0"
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

data "sops_file" "cluster_approle" {
  source_file = "${path.module}/../../openbao/secrets/cluster_approle.sops.yaml"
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

ephemeral "vault_kv_secret_v2" "mikrotik_iac" {
  mount = "infra"
  name  = "mikrotik/iac"
}

provider "routeros" {
  hosturl  = "http://10.0.0.10"
  username = ephemeral.vault_kv_secret_v2.mikrotik_iac.data["username"]
  password = ephemeral.vault_kv_secret_v2.mikrotik_iac.data["password"]
}
