terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "openbao/configuration/terraform.tfstate"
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
  }
}

provider "sops" {}

# Decrypt SOPS-encrypted admin passwords and AppRole credentials via SOPS hybrid PQ age (sops-age-key).
data "sops_file" "openbao" {
  source_file = "${path.module}/../secrets.sops.yaml"
}

data "sops_file" "cluster_approle" {
  source_file = "${var.secrets_dir}/cluster_approle.sops.yaml"
}

data "sops_file" "operator_approle" {
  source_file = "${var.secrets_dir}/operator_approle.sops.yaml"
}

provider "vault" {
  address = var.cluster_address

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.cluster_approle.data["role_id"]
      secret_id = data.sops_file.cluster_approle.data["secret_id"]
    }
  }
}

provider "vault" {
  alias   = "operator"
  address = var.operator_address

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.operator_approle.data["role_id"]
      secret_id = data.sops_file.operator_approle.data["secret_id"]
    }
  }
}
