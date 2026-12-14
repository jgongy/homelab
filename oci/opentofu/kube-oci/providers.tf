terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "oci/kube-oci/terraform.tfstate"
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
    oci = {
      source  = "oracle/oci"
      version = "~> 9.15"
    }
    vault = {
      source  = "hashicorp/vault"
      version = "~> 5.0"
    }
    porkbun = {
      source  = "jianyuan/porkbun"
      version = "~> 0.4"
    }
  }
}

provider "sops" {}

data "sops_file" "oci" {
  source_file = "${path.module}/../oci.sops.yaml"
}

data "sops_file" "openbao" {
  source_file = "${path.module}/../../../openbao/secrets/oci_kube_oci_approle.sops.yaml"
}

data "sops_file" "certmate" {
  source_file = "${path.module}/../../../certmate/secrets/certmate.sops.yaml"
}

provider "porkbun" {
  api_key    = data.sops_file.certmate.data["porkbun_dns_api_key"]
  secret_key = data.sops_file.certmate.data["porkbun_dns_secret_api_key"]
}

provider "oci" {
  tenancy_ocid = data.sops_file.oci.data["tenancy_ocid"]
  user_ocid    = data.sops_file.oci.data["user_ocid"]
  fingerprint  = data.sops_file.oci.data["fingerprint"]
  region       = data.sops_file.oci.data["region"]
  private_key  = data.sops_file.oci.data["private_key"]
}

provider "vault" {
  address          = "https://openbao.internal.jackie.gg"
  skip_child_token = true

  auth_login {
    path = "auth/approle/login"

    parameters = {
      role_id   = data.sops_file.openbao.data["role_id"]
      secret_id = data.sops_file.openbao.data["secret_id"]
    }
  }
}
