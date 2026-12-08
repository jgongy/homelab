terraform {
  required_version = ">= 1.11.0"

  backend "s3" {
    key                         = "oci/state/terraform.tfstate"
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
  }
}

provider "sops" {}

data "sops_file" "oci" {
  source_file = "${path.module}/../oci.sops.yaml"
}

provider "oci" {
  tenancy_ocid = data.sops_file.oci.data["tenancy_ocid"]
  user_ocid    = data.sops_file.oci.data["user_ocid"]
  fingerprint  = data.sops_file.oci.data["fingerprint"]
  region       = data.sops_file.oci.data["region"]
  private_key  = data.sops_file.oci.data["private_key"]
}
