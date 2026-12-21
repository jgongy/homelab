# Cluster policies.
resource "vault_policy" "cluster_admin" {
  name   = "admin"
  policy = file("${path.module}/../configs/policies/cluster-admin.hcl")
}

# Human admin auth via Userpass + Identity group + TOTP MFA.
resource "vault_auth_backend" "cluster_userpass" {
  type        = "userpass"
  description = "Human admin login backend."
}

resource "vault_generic_endpoint" "cluster_admin_user" {
  depends_on = [vault_auth_backend.cluster_userpass]

  path                 = "auth/${vault_auth_backend.cluster_userpass.path}/users/${var.admin_username}"
  ignore_absent_fields = true

  data_json = jsonencode({
    password = data.sops_file.openbao.data["cluster_admin_password"]
  })
}

resource "vault_identity_entity" "cluster_admin" {
  name     = var.admin_username
  policies = []

  metadata = {
    email = "${var.admin_username}@internal.jackie.gg"
  }
}

resource "vault_identity_entity_alias" "cluster_admin_userpass" {
  name           = var.admin_username
  mount_accessor = vault_auth_backend.cluster_userpass.accessor
  canonical_id   = vault_identity_entity.cluster_admin.id
}

resource "vault_identity_group" "cluster_admins" {
  name              = "admins"
  type              = "internal"
  policies          = [vault_policy.cluster_admin.name]
  member_entity_ids = [vault_identity_entity.cluster_admin.id]
}

resource "vault_identity_mfa_totp" "cluster_totp" {
  issuer                  = "OpenBao Homelab"
  algorithm               = "SHA1"
  digits                  = 6
  period                  = 30
  key_size                = 20
  max_validation_attempts = 5
  skew                    = 1
}

resource "vault_identity_mfa_login_enforcement" "cluster_userpass_totp" {
  count = var.enable_userpass_mfa ? 1 : 0

  name                  = "enforce-userpass-totp"
  mfa_method_ids        = [vault_identity_mfa_totp.cluster_totp.method_id]
  auth_method_accessors = [vault_auth_backend.cluster_userpass.accessor]
}

# Rate limit Userpass login attempts to mitigate brute-force attacks on passwords and TOTP.
resource "vault_quota_rate_limit" "cluster_userpass_login" {
  name     = "userpass-login"
  path     = "auth/${vault_auth_backend.cluster_userpass.path}/login"
  rate     = 0.5
  interval = 60
}

# KV v2 secrets engines separated by Kubernetes trust zone.
resource "vault_mount" "kube_dmz" {
  path        = "kube-dmz"
  type        = "kv"
  description = "KV v2 secrets engine for DMZ Kubernetes workloads."

  options = {
    version = "2"
  }
}

resource "vault_mount" "kube_internal" {
  path        = "kube-internal"
  type        = "kv"
  description = "KV v2 secrets engine for internal LAN Kubernetes workloads."

  options = {
    version = "2"
  }
}

resource "vault_mount" "kube_platform" {
  path        = "kube-platform"
  type        = "kv"
  description = "KV v2 secrets engine for platform management Kubernetes cluster."

  options = {
    version = "2"
  }
}

resource "vault_mount" "infra" {
  path        = "infra"
  type        = "kv"
  description = "KV v2 secrets engine for homelab infrastructure IaC credentials."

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

resource "vault_pki_secret_backend_role" "mikrotik_tls" {
  backend                     = vault_mount.pki_tls.path
  name                        = "mikrotik-tls"
  allowed_domains             = ["crs304.switches.internal.jackie.gg"]
  allow_subdomains            = false
  allow_bare_domains          = true
  allow_localhost             = false
  allow_wildcard_certificates = false
  allow_ip_sans               = true
  server_flag                 = true
  client_flag                 = false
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
  ocsp_disable = false
}

resource "vault_pki_secret_backend_role" "bao_client_certmate" {
  backend            = vault_mount.pki_mtls.path
  name               = "bao-client-certmate"
  allowed_domains    = ["node-00.certmate.internal.jackie.gg"]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_openbao_cluster" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-openbao-cluster"
  allowed_domains = [
    "node-00.openbao.internal.jackie.gg",
    "node-01.openbao.internal.jackie.gg",
    "node-02.openbao.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_openbao_operator" {
  backend            = vault_mount.pki_mtls.path
  name               = "bao-client-openbao-operator"
  allowed_domains    = ["node-00.operator.openbao.internal.jackie.gg"]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_proxmox" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-proxmox"
  allowed_domains = [
    "proxmox.cert-sync.openbao.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_technitium" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-technitium"
  allowed_domains = [
    "technitium-00.dns.internal.jackie.gg",
    "technitium-01.dns.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_opnsense" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-opnsense"
  allowed_domains = [
    "opnsense.cert-sync.openbao.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_omni" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-omni"
  allowed_domains = [
    "omni.talos.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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

resource "vault_pki_secret_backend_role" "bao_client_omni_key_rotator" {
  backend = vault_mount.pki_mtls.path
  name    = "bao-client-omni-key-rotator"
  allowed_domains = [
    "key-rotator.omni.talos.internal.jackie.gg",
  ]
  allow_subdomains   = false
  allow_bare_domains = true
  server_flag        = false
  client_flag        = true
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
  depends_on = [vault_policy.cluster_admin]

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

# Dedicated KV v2 secrets engine for CertMate storage backend.
resource "vault_mount" "certmate" {
  path        = "certmate"
  type        = "kv"
  description = "Dedicated KV v2 secrets engine for CertMate certificate storage."

  options = {
    version = "2"
  }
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
  depends_on = [vault_mount.pki_mtls]
  path       = "${vault_mount.pki_mtls.path}/cert/ca"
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

    path "auth/token/renew-self" {
      capabilities = ["update"]
    }
  EOT
}

resource "vault_policy" "cert_reader_openbao_cluster" {
  name = "cert-reader-openbao-cluster"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/openbao.internal.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "cert_reader_openbao_operator" {
  name = "cert-reader-openbao-operator"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/operator.openbao.internal.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "cert_reader_proxmox" {
  name = "cert-reader-proxmox"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/proxmox.internal.jackie.gg" {
      capabilities = ["read"]
    }

    path "infra/data/cert-sync/proxmox" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "cert_reader_technitium" {
  name = "cert-reader-technitium"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/dns.internal.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "cert_reader_opnsense" {
  name = "cert-reader-opnsense"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/router.internal.jackie.gg" {
      capabilities = ["read"]
    }

    path "infra/data/cert-sync/opnsense" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "cert_reader_omni" {
  name = "cert-reader-omni"

  policy = <<-EOT
    path "certmate/data/certmate/certificates/omni.talos.internal.jackie.gg" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_certmate" {
  name = "pki-mtls-renew-certmate"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-certmate" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_openbao_cluster" {
  name = "pki-mtls-renew-openbao-cluster"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-openbao-cluster" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_openbao_operator" {
  name = "pki-mtls-renew-openbao-operator"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-openbao-operator" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_proxmox" {
  name = "pki-mtls-renew-proxmox"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-proxmox" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_technitium" {
  name = "pki-mtls-renew-technitium"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-technitium" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_opnsense" {
  name = "pki-mtls-renew-opnsense"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-opnsense" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_policy" "pki_mtls_renew_omni" {
  name = "pki-mtls-renew-omni"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-omni" {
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

resource "vault_policy" "pki_mtls_renew_omni_key_rotator" {
  name = "pki-mtls-renew-omni-key-rotator"

  policy = <<-EOT
    path "pki-mtls/issue/bao-client-omni-key-rotator" {
      capabilities = ["create", "update"]
    }
  EOT
}

locals {
  admin_bound_cidrs = [
    "10.0.2.0/23",
    "fd0d:5283:9200:2000::/64",
    "10.0.30.0/24",
    "fd0d:5283:9200:3000::/64",
    "10.0.34.0/24",
    "fd0d:5283:9200:3478::/64",
  ]

  kube_platform_worker_bound_cidrs = [
    "fd0d:5283:9200:c101::11/128",
    "fd0d:5283:9200:c101::12/128",
    "fd0d:5283:9200:c101::13/128",
  ]

  omni_sa_approle_consumers = toset([
    "ansible",
  ])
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

resource "vault_cert_auth_backend_role" "certmate_cert_writer" {
  backend               = vault_auth_backend.cert.path
  name                  = "certmate-cert-writer"
  certificate           = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names  = ["node-00.certmate.internal.jackie.gg"]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::24/128"]
  token_policies        = [vault_policy.certmate_storage.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "certmate_mtls_renewer" {
  backend               = vault_auth_backend.cert.path
  name                  = "certmate-mtls-renewer"
  certificate           = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names  = ["node-00.certmate.internal.jackie.gg"]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::24/128"]
  token_policies        = [vault_policy.pki_mtls_renew_certmate.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "openbao_cluster_cert_reader" {
  backend     = vault_auth_backend.cert.path
  name        = "openbao-cluster-cert-reader"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names = [
    "node-00.openbao.internal.jackie.gg",
    "node-01.openbao.internal.jackie.gg",
    "node-02.openbao.internal.jackie.gg",
  ]
  token_bound_cidrs = [
    "fd0d:5283:9200:a000::10/128",
    "fd0d:5283:9200:a000::11/128",
    "fd0d:5283:9200:a000::12/128",
  ]
  token_policies        = [vault_policy.cert_reader_openbao_cluster.name, vault_policy.pki_mtls_renew_openbao_cluster.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "openbao_operator_cert_reader" {
  backend               = vault_auth_backend.cert.path
  name                  = "openbao-operator-cert-reader"
  certificate           = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names  = ["node-00.operator.openbao.internal.jackie.gg"]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::17/128"]
  token_policies        = [vault_policy.cert_reader_openbao_operator.name, vault_policy.pki_mtls_renew_openbao_operator.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "proxmox_cert_reader" {
  backend     = vault_auth_backend.cert.path
  name        = "proxmox-cert-reader"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names = [
    "proxmox.cert-sync.openbao.internal.jackie.gg",
  ]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::25/128"]
  token_policies        = [vault_policy.cert_reader_proxmox.name, vault_policy.pki_mtls_renew_proxmox.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "technitium_cert_reader" {
  backend     = vault_auth_backend.cert.path
  name        = "technitium-cert-reader"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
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
  token_policies        = [vault_policy.cert_reader_technitium.name, vault_policy.pki_mtls_renew_technitium.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "opnsense_cert_reader" {
  backend     = vault_auth_backend.cert.path
  name        = "opnsense-cert-reader"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names = [
    "opnsense.cert-sync.openbao.internal.jackie.gg",
  ]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::25/128"]
  token_policies        = [vault_policy.cert_reader_opnsense.name, vault_policy.pki_mtls_renew_opnsense.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "omni_cert_reader" {
  backend     = vault_auth_backend.cert.path
  name        = "omni-cert-reader"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names = [
    "omni.talos.internal.jackie.gg",
  ]
  token_bound_cidrs     = ["fd0d:5283:9200:a000::80/128"]
  token_policies        = [vault_policy.cert_reader_omni.name, vault_policy.pki_mtls_renew_omni.name]
  token_ttl             = 3600
  token_max_ttl         = 14400
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_cert_auth_backend_role" "omni_key_rotator" {
  backend     = vault_auth_backend.cert.path
  name        = "omni-key-rotator"
  certificate = data.vault_generic_secret.pki_mtls_ca.data["certificate"]
  allowed_common_names = [
    "key-rotator.omni.talos.internal.jackie.gg",
  ]
  token_bound_cidrs = ["fd0d:5283:9200:a000::80/128"]
  token_policies = [
    vault_policy.omni_sa_writer.name,
    vault_policy.pki_mtls_renew_omni_key_rotator.name,
  ]
  token_ttl             = 600
  token_max_ttl         = 1800
  ocsp_enabled          = true
  ocsp_servers_override = ["${var.cluster_address}/v1/${vault_mount.pki_mtls.path}/ocsp"]
  ocsp_fail_open        = false
}

resource "vault_approle_auth_backend_role" "omni_sa" {
  for_each              = local.omni_sa_approle_consumers
  backend               = "approle"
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

  policy = <<-EOT
    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_certmate.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_openbao_cluster.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_openbao_operator.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_proxmox.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_technitium.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_opnsense.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_omni.name}" {
      capabilities = ["create", "update"]
    }

    path "${vault_mount.pki_mtls.path}/issue/${vault_pki_secret_backend_role.bao_client_omni_key_rotator.name}" {
      capabilities = ["create", "update"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "pki_mtls_enroll" {
  backend               = "approle"
  role_name             = "pki-mtls-enroll"
  token_policies        = [vault_policy.pki_mtls_enroll.name]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}

resource "vault_policy" "tailscale_config_writer" {
  name = "tailscale-config-writer"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.infra.path}/metadata/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-oci/tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }

    path "${vault_mount.infra.path}/metadata/kubernetes/kube-oci/tailscale" {
      capabilities = ["create", "read", "update", "delete"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "tailscale_config_writer" {
  backend               = "approle"
  role_name             = "tailscale-config-writer"
  token_policies        = [vault_policy.tailscale_config_writer.name]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}

resource "vault_policy" "mikrotik_iac_reader" {
  name = "mikrotik-iac-reader"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/mikrotik/iac" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "mikrotik_iac_reader" {
  backend               = "approle"
  role_name             = "mikrotik-iac-reader"
  token_policies        = [vault_policy.mikrotik_iac_reader.name]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}

resource "vault_policy" "oci_kube_oci_reader" {
  name = "oci-kube-oci-reader"

  policy = <<-EOT
    path "${vault_mount.infra.path}/data/kubernetes/kube-platform/kamaji-oci-tailscale" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-oci/tailscale" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-oci/wireguard" {
      capabilities = ["read"]
    }

    path "${vault_mount.infra.path}/data/kubernetes/kube-oci/talos-bootstrap/*" {
      capabilities = ["read"]
    }
  EOT
}

resource "vault_approle_auth_backend_role" "oci_kube_oci_reader" {
  backend               = "approle"
  role_name             = "oci-kube-oci-reader"
  token_policies        = [vault_policy.oci_kube_oci_reader.name]
  token_ttl             = 300
  token_max_ttl         = 900
  token_bound_cidrs     = local.admin_bound_cidrs
  secret_id_bound_cidrs = local.admin_bound_cidrs
  secret_id_ttl         = 60
  secret_id_num_uses    = 1
}
