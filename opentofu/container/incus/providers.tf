terraform {
  required_version = "1.13.14"

  required_providers {
    incus = {
      source  = "lxc/incus"
      version = "1.2.1"
    }
  }
}
