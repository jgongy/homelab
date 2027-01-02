locals {
  kube_platform_read_policies = {
    incus_ccm = {
      name  = "kube-platform-incus-ccm"
      paths = ["${vault_mount.kv["infra"].path}/data/kubernetes/kube-platform/incus-ccm"]
    }
    incus_csi = {
      name  = "kube-platform-incus-csi"
      paths = ["${vault_mount.kv["infra"].path}/data/kubernetes/kube-platform/incus-csi"]
    }
    gateway_tls = {
      name  = "kube-platform-gateway-tls"
      paths = ["${vault_mount.kv["certmate"].path}/data/certmate/certificates/platform.kube.internal.jackie.gg"]
    }
    oci_apps_tls = {
      name = "kube-platform-oci-apps-tls"
      paths = [
        "${vault_mount.kv["certmate"].path}/data/certmate/certificates/apps.jackie.gg",
        "${vault_mount.kv["certmate"].path}/data/certmate/certificates/authentik.auth.jackie.gg",
        "${vault_mount.kv["certmate"].path}/data/certmate/certificates/trpt-data.apps.jackie.gg",
      ]
    }
    kamaji_oci_tailscale = {
      name  = "kube-platform-kamaji-oci-tailscale"
      paths = ["${vault_mount.kv["infra"].path}/data/kubernetes/kube-platform/kamaji-oci-tailscale"]
    }
    cluster_kube_home_incus = {
      name = "kube-platform-cluster-kube-home-incus"
      paths = [
        "${vault_mount.kv["infra"].path}/data/kubernetes/kube-home/incus-ccm",
        "${vault_mount.kv["infra"].path}/data/kubernetes/kube-home/incus-csi",
      ]
    }
    omni_kamaji_connector = {
      name = "kube-platform-omni-kamaji-connector"
      paths = [
        "${vault_mount.kv["infra"].path}/data/omni/sa/omni-kamaji-connector",
        "${vault_mount.kv["infra"].path}/data/omni/siderolink",
      ]
    }
    authentik_infra_oidc = {
      name  = "kube-platform-authentik-infra-oidc"
      paths = [for service in sort(keys(var.authentik_infra_oidc_clients)) : "${vault_mount.kv["infra"].path}/data/${service}/oidc"]
    }
  }

  # Ordered to preserve the exact policy HCL string of kube-platform-eso-rotator.
  kube_platform_eso_rotator_roles = [
    "kube-platform-incus-ccm",
    "kube-platform-incus-csi",
    "kube-platform-eso-rotator",
    "kube-platform-openbao-autounseal",
    "kube-platform-openbao-tls",
    "kube-platform-openbao-ca-signer",
    "kube-platform-gateway-tls",
    "kube-platform-cluster-kube-home-incus",
    "kube-platform-omni-kamaji-connector",
    "kube-platform-openbao-tenants-ca-signer",
    "kube-platform-kamaji-oci-tailscale",
    "kube-platform-kube-oci-bootstrap",
    "kube-platform-oci-apps-tls",
    "kube-platform-authentik-infra-oidc",
  ]

  kube_platform_approles = {
    openbao_tls               = { role_name = "kube-platform-openbao-tls", policy = vault_policy.kube_platform_openbao_tls.name }
    openbao_autounseal        = { role_name = "kube-platform-openbao-autounseal", policy = vault_policy.kube_platform_autounseal.name, token_ttl = 3600, token_max_ttl = 86400 }
    openbao_ca_signer         = { role_name = "kube-platform-openbao-ca-signer", policy = vault_policy.kube_platform_openbao_ca_signer.name, token_ttl = 60, token_max_ttl = 120 }
    incus_ccm                 = { role_name = "kube-platform-incus-ccm", policy = vault_policy.kube_platform_read["incus_ccm"].name }
    incus_csi                 = { role_name = "kube-platform-incus-csi", policy = vault_policy.kube_platform_read["incus_csi"].name }
    eso_rotator               = { role_name = "kube-platform-eso-rotator", policy = vault_policy.kube_platform_eso_rotator.name, secret_id_ttl = 604800 }
    gateway_tls               = { role_name = "kube-platform-gateway-tls", policy = vault_policy.kube_platform_read["gateway_tls"].name }
    oci_apps_tls              = { role_name = "kube-platform-oci-apps-tls", policy = vault_policy.kube_platform_read["oci_apps_tls"].name }
    kamaji_oci_tailscale      = { role_name = "kube-platform-kamaji-oci-tailscale", policy = vault_policy.kube_platform_read["kamaji_oci_tailscale"].name }
    cluster_kube_home_incus   = { role_name = "kube-platform-cluster-kube-home-incus", policy = vault_policy.kube_platform_read["cluster_kube_home_incus"].name }
    omni_kamaji_connector     = { role_name = "kube-platform-omni-kamaji-connector", policy = vault_policy.kube_platform_read["omni_kamaji_connector"].name }
    openbao_tenants_ca_signer = { role_name = "kube-platform-openbao-tenants-ca-signer", policy = vault_policy.kube_platform_openbao_tenants_ca_signer.name, token_ttl = 60, token_max_ttl = 120 }
    kube_oci_bootstrap        = { role_name = "kube-platform-kube-oci-bootstrap", policy = vault_policy.kube_platform_kube_oci_bootstrap.name }
    authentik_infra_oidc      = { role_name = "kube-platform-authentik-infra-oidc", policy = vault_policy.kube_platform_read["authentik_infra_oidc"].name }
  }
}

moved {
  from = vault_policy.kube_platform_incus_ccm
  to   = vault_policy.kube_platform_read["incus_ccm"]
}

moved {
  from = vault_policy.kube_platform_incus_csi
  to   = vault_policy.kube_platform_read["incus_csi"]
}

moved {
  from = vault_policy.kube_platform_gateway_tls
  to   = vault_policy.kube_platform_read["gateway_tls"]
}

moved {
  from = vault_policy.kube_platform_oci_apps_tls
  to   = vault_policy.kube_platform_read["oci_apps_tls"]
}

moved {
  from = vault_policy.kube_platform_kv_approles["kamaji_oci_tailscale"]
  to   = vault_policy.kube_platform_read["kamaji_oci_tailscale"]
}

moved {
  from = vault_policy.kube_platform_cluster_kube_home_incus
  to   = vault_policy.kube_platform_read["cluster_kube_home_incus"]
}

moved {
  from = vault_policy.kube_platform_omni_kamaji_connector
  to   = vault_policy.kube_platform_read["omni_kamaji_connector"]
}

moved {
  from = vault_policy.kube_platform_authentik_infra_oidc
  to   = vault_policy.kube_platform_read["authentik_infra_oidc"]
}

resource "vault_policy" "kube_platform_read" {
  for_each = local.kube_platform_read_policies

  name = each.value.name

  policy = "${join("\n\n", [
    for p in each.value.paths : trimspace(<<-EOT
      path "${p}" {
        capabilities = ["read"]
      }
    EOT
    )
  ])}\n"
}

resource "vault_policy" "kube_platform_eso_rotator" {
  name = "kube-platform-eso-rotator"

  policy = "${join("\n\n", [
    for role in local.kube_platform_eso_rotator_roles : trimspace(<<-EOT
      path "auth/approle/role/${role}/secret-id" {
        capabilities = ["create", "update"]
      }
    EOT
    )
  ])}\n"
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
  server_flag        = true  # Server TLS EKU only.
  client_flag        = false # Prevent server certs from authenticating as mTLS clients.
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

resource "vault_policy" "kube_platform_kube_oci_bootstrap" {
  name = "kube-platform-kube-oci-bootstrap"

  policy = <<-EOT
    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/metadata/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["create", "read", "update", "delete"]
    }
  EOT
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_openbao_tls
  to   = vault_approle_auth_backend_role.kube_platform["openbao_tls"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_openbao_autounseal
  to   = vault_approle_auth_backend_role.kube_platform["openbao_autounseal"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_openbao_ca_signer
  to   = vault_approle_auth_backend_role.kube_platform["openbao_ca_signer"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_incus_ccm
  to   = vault_approle_auth_backend_role.kube_platform["incus_ccm"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_incus_csi
  to   = vault_approle_auth_backend_role.kube_platform["incus_csi"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_eso_rotator
  to   = vault_approle_auth_backend_role.kube_platform["eso_rotator"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_gateway_tls
  to   = vault_approle_auth_backend_role.kube_platform["gateway_tls"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_oci_apps_tls
  to   = vault_approle_auth_backend_role.kube_platform["oci_apps_tls"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_kv_approles["kamaji_oci_tailscale"]
  to   = vault_approle_auth_backend_role.kube_platform["kamaji_oci_tailscale"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_cluster_kube_home_incus
  to   = vault_approle_auth_backend_role.kube_platform["cluster_kube_home_incus"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_omni_kamaji_connector
  to   = vault_approle_auth_backend_role.kube_platform["omni_kamaji_connector"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_openbao_tenants_ca_signer
  to   = vault_approle_auth_backend_role.kube_platform["openbao_tenants_ca_signer"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_kube_oci_bootstrap
  to   = vault_approle_auth_backend_role.kube_platform["kube_oci_bootstrap"]
}

moved {
  from = vault_approle_auth_backend_role.kube_platform_authentik_infra_oidc
  to   = vault_approle_auth_backend_role.kube_platform["authentik_infra_oidc"]
}

resource "vault_approle_auth_backend_role" "kube_platform" {
  for_each = local.kube_platform_approles

  role_name             = each.value.role_name
  token_policies        = [each.value.policy]
  token_ttl             = try(each.value.token_ttl, 30)
  token_max_ttl         = try(each.value.token_max_ttl, 60)
  token_bound_cidrs     = local.kube_platform_worker_bound_cidrs
  secret_id_bound_cidrs = local.kube_platform_worker_bound_cidrs
  secret_id_ttl         = try(each.value.secret_id_ttl, 172800)
}
