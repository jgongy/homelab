terraform {
  required_version = "1.13.14"

  backend "s3" {
    key                         = "openbao/vm/terraform.tfstate"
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
    incus = {
      source  = "lxc/incus"
      version = "1.2.1"
    }
  }
}

provider "incus" {
  default_remote = "compute"

  remote {
    name    = "control"
    address = "https://control.cluster.incus.internal.jackie.gg:8443"
  }

  remote {
    name    = "compute"
    address = "https://compute.cluster.incus.internal.jackie.gg:8443"
  }

  remote {
    name     = "images"
    address  = "https://images.linuxcontainers.org"
    protocol = "simplestreams"
    public   = true
  }
}
