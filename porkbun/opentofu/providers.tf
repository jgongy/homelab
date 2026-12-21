terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "porkbun/opentofu/terraform.tfstate"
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
    porkbun = {
      source  = "jianyuan/porkbun"
      version = "~> 0.4"
    }
  }
}

provider "sops" {}

data "sops_file" "certmate" {
  source_file = "${path.module}/../../certmate/secrets/certmate.sops.yaml"
}

provider "porkbun" {
  api_key    = data.sops_file.certmate.data["porkbun_dns_api_key"]
  secret_key = data.sops_file.certmate.data["porkbun_dns_secret_api_key"]
}
