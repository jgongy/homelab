locals {
  kv_mounts = {
    kube_home     = { path = "kube-home", description = "KV v2 secrets engine for home Kubernetes cluster workloads." }
    kube_platform = { path = "kube-platform", description = "KV v2 secrets engine for platform management Kubernetes cluster." }
    infra         = { path = "infra", description = "KV v2 secrets engine for homelab infrastructure IaC credentials." }
    certmate      = { path = "certmate", description = "Dedicated KV v2 secrets engine for CertMate certificate storage." }
  }

  mtls_client_roles = {
    certmate = {
      name            = "bao-client-certmate"
      allowed_domains = ["node-00.certmate.internal.jackie.gg"]
    }
    openbao_cluster = {
      name = "bao-client-openbao-cluster"
      allowed_domains = [
        "node-00.openbao.internal.jackie.gg",
        "node-01.openbao.internal.jackie.gg",
        "node-02.openbao.internal.jackie.gg",
      ]
    }
    openbao_operator = {
      name            = "bao-client-openbao-operator"
      allowed_domains = ["node-00.operator.openbao.internal.jackie.gg"]
    }
    technitium = {
      name = "bao-client-technitium"
      allowed_domains = [
        "technitium-00.dns.internal.jackie.gg",
        "technitium-01.dns.internal.jackie.gg",
      ]
    }
    omni = {
      name            = "bao-client-omni"
      allowed_domains = ["omni.talos.internal.jackie.gg"]
    }
    omni_key_rotator = {
      name            = "bao-client-omni-key-rotator"
      allowed_domains = ["key-rotator.omni.talos.internal.jackie.gg"]
    }
  }

  mtls_client_role_order = [
    "certmate",
    "openbao_cluster",
    "openbao_operator",
    "technitium",
    "omni",
    "omni_key_rotator",
  ]

  cert_reader_domains = {
    openbao_cluster  = { name = "cert-reader-openbao-cluster", domain = "openbao.internal.jackie.gg" }
    openbao_operator = { name = "cert-reader-openbao-operator", domain = "operator.openbao.internal.jackie.gg" }
    technitium       = { name = "cert-reader-technitium", domain = "dns.internal.jackie.gg" }
    omni             = { name = "cert-reader-omni", domain = "omni.talos.internal.jackie.gg" }
  }

  admin_bound_cidrs = [
    "10.0.2.0/23",
    "fd0d:5283:9200:2000::/64",
    "10.0.30.0/24",
    "fd0d:5283:9200:3000::/64",
    "10.0.1.250/32",
    "10.0.1.251/32",
    "fd0d:5283:9200:1000::250/128",
    "fd0d:5283:9200:1000::251/128",
  ]

  kube_platform_worker_bound_cidrs = [
    "fd0d:5283:9200:ca10::11/128",
    "fd0d:5283:9200:ca10::12/128",
    "fd0d:5283:9200:ca10::13/128",
  ]

  omni_sa_approle_consumers = toset([
    "ansible",
  ])

  cert_auth_roles = {
    certmate_cert_writer = {
      name                 = "certmate-cert-writer"
      allowed_common_names = ["node-00.certmate.internal.jackie.gg"]
      token_bound_cidrs    = ["fd0d:5283:9200:a000::24/128"]
      token_policies       = [vault_policy.certmate_storage.name]
    }
    certmate_mtls_renewer = {
      name                 = "certmate-mtls-renewer"
      allowed_common_names = ["node-00.certmate.internal.jackie.gg"]
      token_bound_cidrs    = ["fd0d:5283:9200:a000::24/128"]
      token_policies       = [vault_policy.pki_mtls_renew["certmate"].name]
    }
    openbao_cluster_cert_reader = {
      name = "openbao-cluster-cert-reader"
      allowed_common_names = [
        "node-00.openbao.internal.jackie.gg",
        "node-01.openbao.internal.jackie.gg",
        "node-02.openbao.internal.jackie.gg",
      ]
      token_bound_cidrs = [
        "fd0d:5283:9200:a100::10/128",
        "fd0d:5283:9200:a100::11/128",
        "fd0d:5283:9200:a100::12/128",
      ]
      token_policies = [vault_policy.cert_reader["openbao_cluster"].name, vault_policy.pki_mtls_renew["openbao_cluster"].name]
    }
    openbao_operator_cert_reader = {
      name                 = "openbao-operator-cert-reader"
      allowed_common_names = ["node-00.operator.openbao.internal.jackie.gg"]
      token_bound_cidrs    = ["fd0d:5283:9200:a000::17/128"]
      token_policies       = [vault_policy.cert_reader["openbao_operator"].name, vault_policy.pki_mtls_renew["openbao_operator"].name]
    }
    technitium_cert_reader = {
      name = "technitium-cert-reader"
      allowed_common_names = [
        "technitium-00.dns.internal.jackie.gg",
        "technitium-01.dns.internal.jackie.gg",
      ]
      token_bound_cidrs = [
        "10.0.53.5/32",
        "10.0.53.6/32",
        "fd0d:5283:9200:5300::5/128",
        "fd0d:5283:9200:5300::6/128",
      ]
      token_policies = [vault_policy.cert_reader["technitium"].name, vault_policy.pki_mtls_renew["technitium"].name]
    }
    omni_cert_reader = {
      name                 = "omni-cert-reader"
      allowed_common_names = ["omni.talos.internal.jackie.gg"]
      token_bound_cidrs    = ["fd0d:5283:9200:a000::80/128"]
      token_policies       = [vault_policy.cert_reader["omni"].name, vault_policy.pki_mtls_renew["omni"].name]
    }
    omni_key_rotator = {
      name                 = "omni-key-rotator"
      allowed_common_names = ["key-rotator.omni.talos.internal.jackie.gg"]
      token_bound_cidrs    = ["fd0d:5283:9200:a000::80/128"]
      token_policies = [
        vault_policy.omni_sa_writer.name,
        vault_policy.pki_mtls_renew["omni_key_rotator"].name,
      ]
      token_ttl     = 600
      token_max_ttl = 1800
    }
  }

  admin_approles = {
    pki_mtls_enroll         = { role_name = "pki-mtls-enroll", policy = vault_policy.pki_mtls_enroll.name }
    tailscale_config_writer = { role_name = "tailscale-config-writer", policy = vault_policy.tailscale_config_writer.name }
    mikrotik_iac_reader     = { role_name = "mikrotik-iac-reader", policy = vault_policy.mikrotik_iac_reader.name }
    oci_kube_oci_reader     = { role_name = "oci-kube-oci-reader", policy = vault_policy.oci_kube_oci_reader.name }
  }
}

# Cluster policies.
resource "vault_policy" "cluster_admin" {
  name   = "admin"
  policy = file("${path.module}/../configs/policies/cluster-admin.hcl")
}

# KV v2 secrets engines separated by trust zone.
moved {
  from = vault_mount.kube_home
  to   = vault_mount.kv["kube_home"]
}

moved {
  from = vault_mount.kube_platform
  to   = vault_mount.kv["kube_platform"]
}

moved {
  from = vault_mount.infra
  to   = vault_mount.kv["infra"]
}

moved {
  from = vault_mount.certmate
  to   = vault_mount.kv["certmate"]
}

resource "vault_mount" "kv" {
  for_each = local.kv_mounts

  path        = each.value.path
  type        = "kv"
  description = each.value.description

  options = {
    version = "2"
  }
}

# Transit secrets engine for downstream Kubernetes OpenBao auto-unseal.
resource "vault_mount" "transit" {
  path        = "transit"
  type        = "transit"
  description = "Transit secrets engine for downstream Kubernetes OpenBao auto-unseal."
}

resource "vault_transit_secret_backend_key" "kube_platform_autounseal" {
  backend = vault_mount.transit.path
  name    = "kube-platform-autounseal-key"
}

resource "vault_policy" "kube_platform_autounseal" {
  name = "kube-platform-autounseal"

  policy = <<-EOT
    path "transit/encrypt/${vault_transit_secret_backend_key.kube_platform_autounseal.name}" {
      capabilities = ["update"]
    }

    path "transit/decrypt/${vault_transit_secret_backend_key.kube_platform_autounseal.name}" {
      capabilities = ["update"]
    }
  EOT
}

# Server TLS PKI intermediate CA mount and issuance roles.
resource "vault_mount" "pki_tls" {
  path                  = "pki-tls"
  type                  = "pki"
  description           = "Internal server TLS intermediate certificate authority"
  max_lease_ttl_seconds = 94608000
}

resource "vault_pki_secret_backend_config_urls" "pki_tls" {
  backend                 = vault_mount.pki_tls.path
  issuing_certificates    = ["${var.cluster_address}/v1/pki-tls/ca"]
  crl_distribution_points = ["${var.cluster_address}/v1/pki-tls/crl"]
}

resource "vault_pki_secret_backend_crl_config" "pki_tls" {
  backend      = vault_mount.pki_tls.path
  expiry       = "72h"
  auto_rebuild = true
  ocsp_disable = true
}

resource "vault_pki_secret_backend_role" "openbao_self" {
  backend            = vault_mount.pki_tls.path
  name               = "openbao-self"
  allowed_domains    = ["openbao.internal.jackie.gg"]
  allow_subdomains   = true
  allow_bare_domains = true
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

resource "vault_pki_secret_backend_role" "mikrotik_tls" {
  backend                     = vault_mount.pki_tls.path
  name                        = "mikrotik-tls"
  allowed_domains             = ["crs304.switches.internal.jackie.gg"]
  allow_subdomains            = false # Restrict issuance to the exact switch FQDN.
  allow_bare_domains          = true
  allow_localhost             = false # Disallow localhost SANs on infrastructure leaf certs.
  allow_wildcard_certificates = false # Disallow wildcard SANs on switch leaf certs.
  allow_ip_sans               = true
  server_flag                 = true  # Server TLS EKU only.
  client_flag                 = false # Prevent switch cert from authenticating as an mTLS client.
  max_ttl                     = "31536000"
  ttl                         = "31536000"
  key_type                    = "ec"
  key_bits                    = 256
  country                     = ["US"]
  province                    = ["NY"]
  locality                    = ["NY"]
  organization                = ["Homelab"]
  ou                          = ["Homelab CA"]
}

# Client mTLS PKI intermediate CA mount and issuance roles.
resource "vault_mount" "pki_mtls" {
  path                  = "pki-mtls"
  type                  = "pki"
  description           = "Internal client mTLS intermediate certificate authority"
  max_lease_ttl_seconds = 94608000
}

resource "vault_pki_secret_backend_config_urls" "pki_mtls" {
  backend                 = vault_mount.pki_mtls.path
  issuing_certificates    = ["${var.cluster_address}/v1/pki-mtls/ca"]
  crl_distribution_points = ["${var.cluster_address}/v1/pki-mtls/crl"]
  ocsp_servers            = ["${var.cluster_address}/v1/pki-mtls/ocsp"]
}

resource "vault_pki_secret_backend_crl_config" "pki_mtls" {
  backend      = vault_mount.pki_mtls.path
  expiry       = "72h"
  auto_rebuild = true
  ocsp_disable = false # Keep OCSP active for fail-closed mTLS revocation checks.
}

moved {
  from = vault_pki_secret_backend_role.bao_client_certmate
  to   = vault_pki_secret_backend_role.mtls_client["certmate"]
}

moved {
  from = vault_pki_secret_backend_role.bao_client_openbao_cluster
  to   = vault_pki_secret_backend_role.mtls_client["openbao_cluster"]
}

moved {
  from = vault_pki_secret_backend_role.bao_client_openbao_operator
  to   = vault_pki_secret_backend_role.mtls_client["openbao_operator"]
}

moved {
  from = vault_pki_secret_backend_role.bao_client_technitium
  to   = vault_pki_secret_backend_role.mtls_client["technitium"]
}

moved {
  from = vault_pki_secret_backend_role.bao_client_omni
  to   = vault_pki_secret_backend_role.mtls_client["omni"]
}

moved {
  from = vault_pki_secret_backend_role.bao_client_omni_key_rotator
  to   = vault_pki_secret_backend_role.mtls_client["omni_key_rotator"]
}

resource "vault_pki_secret_backend_role" "mtls_client" {
  for_each = local.mtls_client_roles

  backend            = vault_mount.pki_mtls.path
  name               = each.value.name
  allowed_domains    = each.value.allowed_domains
  allow_subdomains   = false # Restrict mTLS identities to exact host FQDNs.
  allow_bare_domains = true
  server_flag        = false # Prevent mTLS client certs from being used as TLS servers.
  client_flag        = true  # Client mTLS EKU only.
  max_ttl            = "2592000"
  ttl                = "2592000"
  key_type           = "ec"
  key_bits           = 384
  country            = ["US"]
  province           = ["NY"]
  locality           = ["NY"]
  organization       = ["Homelab"]
  ou                 = ["Homelab mTLS"]
}

# Kubernetes workload pathlen:2 PKI intermediate CA mount.
resource "vault_mount" "pki_kube" {
  path                  = "pki-kube"
  type                  = "pki"
  description           = "Kubernetes workload PKI intermediate certificate authority"
  max_lease_ttl_seconds = 157680000
}

resource "vault_pki_secret_backend_config_urls" "pki_kube" {
  backend                 = vault_mount.pki_kube.path
  issuing_certificates    = ["${var.cluster_address}/v1/pki-kube/ca"]
  crl_distribution_points = ["${var.cluster_address}/v1/pki-kube/crl"]
}

resource "vault_pki_secret_backend_crl_config" "pki_kube" {
  backend      = vault_mount.pki_kube.path
  expiry       = "72h"
  auto_rebuild = true
  ocsp_disable = true
}

# Client mTLS auth backend and scoped policies.
resource "vault_auth_backend" "cert" {
  type        = "cert"
  description = "Internal mTLS client certificate authentication."

  tune {
    max_lease_ttl = "4h"
  }
}

data "vault_generic_secret" "pki_mtls_ca" {
  path = "${vault_mount.pki_mtls.path}/cert/ca"
}

resource "vault_policy" "certmate_storage" {
  name = "certmate-storage"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/*" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "certmate/metadata/certmate/certificates" {
      capabilities = ["list"]
    }

    path "certmate/metadata/certmate/certificates/*" {
      capabilities = ["read", "list", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/data/${vault_kv_secret_v2.infra_oidc["certmate"].name}" {
      capabilities = ["read"]
    }

    path "auth/token/renew-self" {
      capabilities = ["update"]
    }
  EOT
}

moved {
  from = vault_policy.cert_reader_openbao_cluster
  to   = vault_policy.cert_reader["openbao_cluster"]
}

moved {
  from = vault_policy.cert_reader_openbao_operator
  to   = vault_policy.cert_reader["openbao_operator"]
}

moved {
  from = vault_policy.cert_reader_technitium
  to   = vault_policy.cert_reader["technitium"]
}

moved {
  from = vault_policy.cert_reader_omni
  to   = vault_policy.cert_reader["omni"]
}

resource "vault_policy" "cert_reader" {
  for_each = local.cert_reader_domains

  name = each.value.name

  policy = <<-EOT
    path "certmate/data/certmate/certificates/${each.value.domain}" {
      capabilities = ["read"]
    }
  EOT
}

moved {
  from = vault_policy.pki_mtls_renew_certmate
  to   = vault_policy.pki_mtls_renew["certmate"]
}

moved {
  from = vault_policy.pki_mtls_renew_openbao_cluster
  to   = vault_policy.pki_mtls_renew["openbao_cluster"]
}

moved {
  from = vault_policy.pki_mtls_renew_openbao_operator
  to   = vault_policy.pki_mtls_renew["openbao_operator"]
}

moved {
  from = vault_policy.pki_mtls_renew_technitium
  to   = vault_policy.pki_mtls_renew["technitium"]
}

moved {
  from = vault_policy.pki_mtls_renew_omni
  to   = vault_policy.pki_mtls_renew["omni"]
}

moved {
  from = vault_policy.pki_mtls_renew_omni_key_rotator
  to   = vault_policy.pki_mtls_renew["omni_key_rotator"]
}

resource "vault_policy" "pki_mtls_renew" {
  for_each = local.mtls_client_roles

  name = "pki-mtls-renew-${replace(each.key, "_", "-")}"

  policy = <<-EOT
    path "pki-mtls/issue/${each.value.name}" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "omni_sa_writer" {
  name = "omni-sa-writer"

  policy = <<-EOT
    path "infra/data/omni/sa/*" {
      capabilities = ["create", "update"]
    }

    path "infra/metadata/omni/sa/*" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "omni_sa_reader" {
  for_each = local.omni_sa_approle_consumers
  name     = "omni-sa-reader-${each.key}"

  policy = <<-EOT
    path "infra/data/omni/sa/${each.key}" {
      capabilities = ["read"]
    }
  EOT
}

moved {
  from = vault_cert_auth_backend_role.certmate_cert_writer
  to   = vault_cert_auth_backend_role.this["certmate_cert_writer"]
}

moved {
  from = vault_cert_auth_backend_role.certmate_mtls_renewer
  to   = vault_cert_auth_backend_role.this["certmate_mtls_renewer"]
}

moved {
  from = vault_cert_auth_backend_role.openbao_cluster_cert_reader
  to   = vault_cert_auth_backend_role.this["openbao_cluster_cert_reader"]
}

moved {
  from = vault_cert_auth_backend_role.openbao_operator_cert_reader
  to   = vault_cert_auth_backend_role.this["openbao_operator_cert_reader"]
}

moved {
  from = vault_cert_auth_backend_role.technitium_cert_reader
  to   = vault_cert_auth_backend_role.this["technitium_cert_reader"]
}

moved {
  from = vault_cert_auth_backend_role.omni_cert_reader
  to   = vault_cert_auth_backend_role.this["omni_cert_reader"]
}

moved {
  from = vault_cert_auth_backend_role.omni_key_rotator
  to   = vault_cert_auth_backend_role.this["omni_key_rotator"]
}

resource "vault_cert_auth_backend_role" "this" {
  for_each = local.cert_auth_roles

  backend               = vault_auth_backend.cert.path
  name                  = each.value.name
  certificate           = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names  = each.value.allowed_common_names
  token_bound_cidrs     = each.value.token_bound_cidrs
  token_policies        = each.value.token_policies
  token_ttl             = try(each.value.token_ttl, 3600)
  token_max_ttl         = try(each.value.token_max_ttl, 14400)
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false # Fail closed if the OCSP responder is unreachable.
}

resource "vault_approle_auth_backend_role" "omni_sa" {
  for_each              = local.omni_sa_approle_consumers
  role_name             = "omni-${each.key}"
  token_policies        = [vault_policy.omni_sa_reader[each.key].name]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}

resource "vault_policy" "pki_mtls_enroll" {
  name = "pki-mtls-enroll"

  policy = "${join("\n\n", [
    for k in local.mtls_client_role_order : trimspace(<<-EOT
      path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.mtls_client[k].name}" {
        capabilities = ["create", "update"]
      }
    EOT
    )
  ])}\n"
}

resource "vault_policy" "tailscale_config_writer" {
  name = "tailscale-config-writer"

  policy = <<-EOT
    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/metadata/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-oci/tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/metadata/kubernetes/kube-oci/tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/data/tailscale/homelab-routers" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.kv["infra"].path}/metadata/tailscale/homelab-routers" {
      capabilities = ["create", "read", "update", "delete"]
    }
  EOT
}

resource "vault_policy" "mikrotik_iac_reader" {
  name = "mikrotik-iac-reader"

  policy = <<-EOT
    path "${vault_mount.kv["infra"].path}/data/mikrotik/iac" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "oci_kube_oci_reader" {
  name = "oci-kube-oci-reader"

  policy = <<-EOT
    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["read"]
    }

    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-oci/tailscale" {
      capabilities = ["read"]
    }

    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-oci/wireguard" {
      capabilities = ["read"]
    }

    path "${vault_mount.kv["infra"].path}/data/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["read"]
    }
  EOT
}

moved {
  from = vault_approle_auth_backend_role.pki_mtls_enroll
  to   = vault_approle_auth_backend_role.admin_scoped["pki_mtls_enroll"]
}

moved {
  from = vault_approle_auth_backend_role.tailscale_config_writer
  to   = vault_approle_auth_backend_role.admin_scoped["tailscale_config_writer"]
}

moved {
  from = vault_approle_auth_backend_role.mikrotik_iac_reader
  to   = vault_approle_auth_backend_role.admin_scoped["mikrotik_iac_reader"]
}

moved {
  from = vault_approle_auth_backend_role.oci_kube_oci_reader
  to   = vault_approle_auth_backend_role.admin_scoped["oci_kube_oci_reader"]
}

resource "vault_approle_auth_backend_role" "admin_scoped" {
  for_each = local.admin_approles

  role_name             = each.value.role_name
  token_policies        = [each.value.policy]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}
