resource "vault_policy" "kube_internal_proxmox_ccm" {
  name = "kube-internal-proxmox-ccm"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-internal/proxmox-ccm" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "kube_internal_proxmox_csi" {
  name = "kube-internal-proxmox-csi"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-internal/proxmox-csi" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "kube_internal_eso_rotator" {
  name = "kube-internal-eso-rotator"

  policy = <<-EOT
    path "auth/approle/role/kube-internal-proxmox-ccm/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-internal-proxmox-csi/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-internal-eso-rotator/secret-id" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_internal_proxmox_ccm" {
  backend               = "approle"
  role_name             = "kube-internal-proxmox-ccm"
  token_policies        = [vault_policy.kube_internal_proxmox_ccm.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = ["10.0.14.2/32"]
  secret_id_bound_cidrs = ["10.0.14.2/32"]
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_internal_proxmox_csi" {
  backend               = "approle"
  role_name             = "kube-internal-proxmox-csi"
  token_policies        = [vault_policy.kube_internal_proxmox_csi.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = ["10.0.14.2/32"]
  secret_id_bound_cidrs = ["10.0.14.2/32"]
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_internal_eso_rotator" {
  backend               = "approle"
  role_name             = "kube-internal-eso-rotator"
  token_policies        = [vault_policy.kube_internal_eso_rotator.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = ["10.0.14.2/32"]
  secret_id_bound_cidrs = ["10.0.14.2/32"]
  secret_id_ttl         = 604800
}
