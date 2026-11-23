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
  }
}

provider "sops" {}

# Decrypt SOPS-encrypted admin passwords via local gpg-agent and pinentry-mac.
data "sops_file" "openbao" {
  source_file = "${path.module}/../secrets.sops.yaml"
}

locals {
  cluster_approle  = jsondecode(file("${var.secrets_dir}/cluster_approle.json"))
  operator_approle = jsondecode(file("${var.secrets_dir}/operator_approle.json"))
}

provider "vault" {
  address = var.cluster_address

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = local.cluster_approle.role_id
      secret_id = local.cluster_approle.secret_id
    }
  }
}

provider "vault" {
  alias   = "operator"
  address = var.operator_address

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = local.operator_approle.role_id
      secret_id = local.operator_approle.secret_id
    }
  }
}
