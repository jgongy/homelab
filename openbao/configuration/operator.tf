# Operator policies.
resource "vault_policy" "operator_admin" {
  provider = vault.operator
  name     = "operator-admin"
  policy   = file("${path.module}/../configs/policies/operator-admin.hcl")
}

resource "vault_policy" "operator_autounseal" {
  provider = vault.operator
  name     = "autounseal"
  policy   = file("${path.module}/../configs/transit-autounseal-policy.hcl")
}

# Human userpass login is intentionally omitted: the operator node is strictly for
# SOPS-backed auto-unseal, AppRole automation, and break-glass root-token recovery.
