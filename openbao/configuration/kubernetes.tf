resource "vault_policy" "kube_platform_proxmox_ccm" {
  name = "kube-platform-proxmox-ccm"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-platform/proxmox-ccm" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "kube_platform_proxmox_csi" {
  name = "kube-platform-proxmox-csi"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-platform/proxmox-csi" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "kube_platform_gateway_tls" {
  name = "kube-platform-gateway-tls"

  policy = <<-EOT
    path "${vault_mount.certmate.path}/data/certmate/certificates/platform.kube.internal.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "kube_platform_eso_rotator" {
  name = "kube-platform-eso-rotator"

  policy = <<-EOT
    path "auth/approle/role/kube-platform-proxmox-ccm/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-proxmox-csi/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-eso-rotator/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-openbao-autounseal/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-openbao-tls/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-openbao-ca-signer/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-gateway-tls/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-capi-proxmox/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-tenant-internal-proxmox/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-tenant-dmz-proxmox/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-tenant-home-proxmox/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-openbao-tenants-ca-signer/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-kamaji-oci-tailscale/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-kube-oci-bootstrap/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-oci-apps-tls/secret-id" {
      capabilities = ["create", "update"]
    }

    path "auth/approle/role/kube-platform-authentik-infra-oidc/secret-id" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_pki_secret_backend_role" "kube_platform_openbao_server" {
  backend = vault_mount.pki_tls.path
  name    = "kube-platform-openbao-server"
  allowed_domains = [
    "openbao.openbao.svc",
    "openbao.openbao.svc.cluster.local",
    "openbao-internal.openbao.svc.cluster.local",
  ]
  allow_subdomains   = true
  allow_bare_domains = true
  allow_localhost    = true
  allow_ip_sans      = true
  server_flag        = true
  client_flag        = false
  max_ttl            = "7776000"
  ttl                = "2592000"
  key_type           = "ec"
  key_bits           = 384
  country            = ["US"]
  province           = ["NY"]
  locality           = ["NY"]
  organization       = ["Homelab"]
  ou                 = ["Homelab CA"]
}

resource "vault_policy" "kube_platform_openbao_tls" {
  name = "kube-platform-openbao-tls"

  policy = <<-EOT
    path "${vault_mount.pki_tls.path}/issue/${vault_pki_secret_backend_role.kube_platform_openbao_server.name}" {
      capabilities = ["update"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_openbao_tls" {
  backend               = "approle"
  role_name             = "kube-platform-openbao-tls"
  token_policies        = [vault_policy.kube_platform_openbao_tls.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_platform_openbao_autounseal" {
  backend               = "approle"
  role_name             = "kube-platform-openbao-autounseal"
  token_policies        = [vault_policy.kube_platform_autounseal.name]
  token_ttl             = 3600
  token_max_ttl         = 86400
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_openbao_ca_signer" {
  name = "kube-platform-openbao-ca-signer"

  policy = <<-EOT
    path "${vault_mount.pki_kube.path}/root/sign-intermediate" {
      capabilities        = ["update"]
      required_parameters = ["csr", "max_path_length", "permitted_dns_domains"]
      allowed_parameters = {
        "csr"                   = []
        "common_name"           = ["kube-platform Workload Intermediate CA", "kube-platform Zero Trust Device CA"]
        "format"                = ["pem"]
        "ttl"                   = ["26280h"]
        "max_path_length"       = [0, "0"]
        "permitted_dns_domains" = ["platform.kube.internal.jackie.gg,cluster.local,svc", "devices.platform.kube.internal.jackie.gg"]
        "use_csr_values"        = [false, "false"]
        "country"               = ["US"]
        "province"              = ["NY"]
        "locality"              = ["NY"]
        "organization"          = ["Homelab"]
        "ou"                    = ["Homelab CA"]
      }
    }

    path "${vault_mount.pki_kube.path}/cert/ca_chain" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_openbao_ca_signer" {
  backend               = "approle"
  role_name             = "kube-platform-openbao-ca-signer"
  token_policies        = [vault_policy.kube_platform_openbao_ca_signer.name]
  token_ttl             = 60
  token_max_ttl         = 120
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_platform_proxmox_ccm" {
  backend               = "approle"
  role_name             = "kube-platform-proxmox-ccm"
  token_policies        = [vault_policy.kube_platform_proxmox_ccm.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_platform_proxmox_csi" {
  backend               = "approle"
  role_name             = "kube-platform-proxmox-csi"
  token_policies        = [vault_policy.kube_platform_proxmox_csi.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_approle_auth_backend_role" "kube_platform_eso_rotator" {
  backend               = "approle"
  role_name             = "kube-platform-eso-rotator"
  token_policies        = [vault_policy.kube_platform_eso_rotator.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 604800
}

resource "vault_approle_auth_backend_role" "kube_platform_gateway_tls" {
  backend               = "approle"
  role_name             = "kube-platform-gateway-tls"
  token_policies        = [vault_policy.kube_platform_gateway_tls.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_oci_apps_tls" {
  name = "kube-platform-oci-apps-tls"

  policy = <<-EOT
    path "${vault_mount.certmate.path}/data/certmate/certificates/apps.jackie.gg" {
      capabilities = ["read"]
    }

    path "${vault_mount.certmate.path}/data/certmate/certificates/authentik.auth.jackie.gg" {
      capabilities = ["read"]
    }

    path "${vault_mount.certmate.path}/data/certmate/certificates/trpt-data.apps.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_oci_apps_tls" {
  backend               = "approle"
  role_name             = "kube-platform-oci-apps-tls"
  token_policies        = [vault_policy.kube_platform_oci_apps_tls.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

locals {
  kube_platform_kv_approles = {
    capi_proxmox = {
      name        = "kube-platform-capi-proxmox"
      secret_path = "${vault_mount.infra.path}/data/kubernetes/kube-platform/capi-proxmox"
    }
    kamaji_oci_tailscale = {
      name        = "kube-platform-kamaji-oci-tailscale"
      secret_path = "${vault_mount.infra.path}/data/kubernetes/kube-platform/kamaji-oci-tailscale"
    }
  }
}

resource "vault_policy" "kube_platform_kv_approles" {
  for_each = local.kube_platform_kv_approles

  name = each.value.name

  policy = <<-EOT
    path "${each.value.secret_path}" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_kv_approles" {
  for_each = local.kube_platform_kv_approles

  backend               = "approle"
  role_name             = each.value.name
  token_policies        = [vault_policy.kube_platform_kv_approles[each.key].name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_tenant_internal_proxmox" {
  name = "kube-platform-tenant-internal-proxmox"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-internal/proxmox-ccm" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-internal/proxmox-csi" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_tenant_internal_proxmox" {
  backend               = "approle"
  role_name             = "kube-platform-tenant-internal-proxmox"
  token_policies        = [vault_policy.kube_platform_tenant_internal_proxmox.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_tenant_dmz_proxmox" {
  name = "kube-platform-tenant-dmz-proxmox"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-dmz/proxmox-ccm" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-dmz/proxmox-csi" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_tenant_dmz_proxmox" {
  backend               = "approle"
  role_name             = "kube-platform-tenant-dmz-proxmox"
  token_policies        = [vault_policy.kube_platform_tenant_dmz_proxmox.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_tenant_home_proxmox" {
  name = "kube-platform-tenant-home-proxmox"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-home/proxmox-ccm" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-home/proxmox-csi" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_tenant_home_proxmox" {
  backend               = "approle"
  role_name             = "kube-platform-tenant-home-proxmox"
  token_policies        = [vault_policy.kube_platform_tenant_home_proxmox.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_openbao_tenants_ca_signer" {
  name = "kube-platform-openbao-tenants-ca-signer"

  policy = <<-EOT
    path "${vault_mount.pki_kube.path}/root/sign-intermediate" {
      capabilities        = ["update"]
      required_parameters = ["csr", "max_path_length", "permitted_dns_domains"]
      allowed_parameters = {
        "csr"                   = []
        "common_name"           = ["kube-platform Tenants Intermediate CA"]
        "format"                = ["pem"]
        "ttl"                   = ["26280h"]
        "max_path_length"       = [1, "1"]
        "permitted_dns_domains" = ["tenants.platform.kube.internal.jackie.gg,tenants.platform.kube.dmz.jackie.gg,cluster.local,svc"]
        "use_csr_values"        = [false, "false"]
        "country"               = ["US"]
        "province"              = ["NY"]
        "locality"              = ["NY"]
        "organization"          = ["Homelab"]
        "ou"                    = ["Homelab CA"]
      }
    }

    path "${vault_mount.pki_kube.path}/cert/ca_chain" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_openbao_tenants_ca_signer" {
  backend               = "approle"
  role_name             = "kube-platform-openbao-tenants-ca-signer"
  token_policies        = [vault_policy.kube_platform_openbao_tenants_ca_signer.name]
  token_ttl             = 60
  token_max_ttl         = 120
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_kube_oci_bootstrap" {
  name = "kube-platform-kube-oci-bootstrap"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.infra.path}/metadata/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["create", "read", "update", "delete"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "kube_platform_kube_oci_bootstrap" {
  backend               = "approle"
  role_name             = "kube-platform-kube-oci-bootstrap"
  token_policies        = [vault_policy.kube_platform_kube_oci_bootstrap.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}

resource "vault_policy" "kube_platform_authentik_infra_oidc" {
  name = "kube-platform-authentik-infra-oidc"

  policy = "${join("\n\n", [
    for service in sort(keys(var.authentik_infra_oidc_clients)) : trimspace(<<-EOT
      path "${vault_mount.infra.path}/data/${service}/oidc" {
        capabilities = ["read"]
      }
    EOT
    )
  ])}\n"
}

resource "vault_approle_auth_backend_role" "kube_platform_authentik_infra_oidc" {
  backend               = "approle"
  role_name             = "kube-platform-authentik-infra-oidc"
  token_policies        = [vault_policy.kube_platform_authentik_infra_oidc.name]
  token_ttl             = 30
  token_max_ttl         = 60
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = 172800
}
