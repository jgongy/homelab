locals {
  tenancy_ocid = data.sops_file.oci.data["tenancy_ocid"]
  region       = data.sops_file.oci.data["region"]
}

data "oci_objectstorage_namespace" "this" {
  compartment_id = local.tenancy_ocid
}

data "oci_identity_domains" "default" {
  compartment_id = local.tenancy_ocid
  display_name   = "Default"
}

resource "oci_identity_compartment" "homelab" {
  compartment_id = local.tenancy_ocid
  name           = "homelab"
  description    = "Compartment for homelab OpenTofu state and supporting OCI resources."
}

resource "oci_objectstorage_bucket" "tofu_state" {
  compartment_id = oci_identity_compartment.homelab.id
  namespace      = data.oci_objectstorage_namespace.this.namespace
  name           = "homelab-tofu-state"
  access_type    = "NoPublicAccess" # Explicitly keep remote state bucket private.
  versioning     = "Enabled"
}

resource "oci_identity_domains_user" "tofu_state" {
  idcs_endpoint  = data.oci_identity_domains.default.domains[0].url
  schemas        = ["urn:ietf:params:scim:schemas:core:2.0:User", "urn:ietf:params:scim:schemas:oracle:idcs:extension:user:User", "urn:ietf:params:scim:schemas:oracle:idcs:extension:capabilities:User"]
  attribute_sets = ["all"]
  user_name      = "tofu-state"
  display_name   = "tofu-state"
  description    = "Least-privilege service user for OpenTofu remote state storage."
  force_delete   = true

  name {
    given_name  = "Tofu"
    family_name = "State"
  }

  emails {
    type    = "work"
    value   = "tofu-state@internal.jackie.gg"
    primary = true
  }

  emails {
    type    = "recovery"
    value   = "tofu-state+recovery@internal.jackie.gg"
    primary = false
  }

  urnietfparamsscimschemasoracleidcsextensionuser_user {
    bypass_notification = true
    service_user        = false
  }

  urnietfparamsscimschemasoracleidcsextensioncapabilities_user {
    can_use_api_keys                 = false
    can_use_auth_tokens              = false
    can_use_console                  = false
    can_use_console_password         = false
    can_use_customer_secret_keys     = true
    can_use_db_credentials           = false
    can_use_oauth2client_credentials = false
    can_use_smtp_credentials         = false
  }

  lifecycle {
    ignore_changes = [
      schemas,
      urnietfparamsscimschemasoracleidcsextensionuser_user[0].bypass_notification,
    ]
  }
}

resource "oci_identity_domains_group" "tofu_state_writers" {
  idcs_endpoint  = data.oci_identity_domains.default.domains[0].url
  schemas        = ["urn:ietf:params:scim:schemas:core:2.0:Group", "urn:ietf:params:scim:schemas:oracle:idcs:extension:group:Group"]
  attribute_sets = ["all"]
  display_name   = "tofu-state-writers"

  members {
    type  = "User"
    value = oci_identity_domains_user.tofu_state.id
  }

  urnietfparamsscimschemasoracleidcsextensiongroup_group {
    description = "Group granted read/write access to the homelab-tofu-state bucket."
  }

  lifecycle {
    ignore_changes = [schemas]
  }
}

resource "oci_identity_domains_customer_secret_key" "tofu_state" {
  idcs_endpoint  = data.oci_identity_domains.default.domains[0].url
  schemas        = ["urn:ietf:params:scim:schemas:oracle:idcs:CustomerSecretKey"]
  attribute_sets = ["all"]
  display_name   = "homelab-tofu-state-s3"
  description    = "S3 compatibility key for OpenTofu remote state backend."

  user {
    value = oci_identity_domains_user.tofu_state.id
  }

  lifecycle {
    ignore_changes = [schemas]
  }
}

resource "oci_identity_policy" "tofu_state" {
  compartment_id = local.tenancy_ocid
  name           = "homelab-tofu-state"
  description    = "Allow OpenTofu service user group to manage state objects and OCI Object Storage to enforce lifecycle rules."
  statements = [
    "Allow service objectstorage-${local.region} to manage object-family in compartment ${oci_identity_compartment.homelab.name}",
    "Allow group '${data.oci_identity_domains.default.domains[0].display_name}'/'${oci_identity_domains_group.tofu_state_writers.display_name}' to read buckets in compartment ${oci_identity_compartment.homelab.name} where target.bucket.name='${oci_objectstorage_bucket.tofu_state.name}'",
    "Allow group '${data.oci_identity_domains.default.domains[0].display_name}'/'${oci_identity_domains_group.tofu_state_writers.display_name}' to manage objects in compartment ${oci_identity_compartment.homelab.name} where all {target.bucket.name='${oci_objectstorage_bucket.tofu_state.name}', request.permission != 'OBJECT_VERSION_DELETE'}",
  ]
}

resource "oci_objectstorage_object_lifecycle_policy" "tofu_state" {
  namespace = data.oci_objectstorage_namespace.this.namespace
  bucket    = oci_objectstorage_bucket.tofu_state.name

  rules {
    name        = "delete-previous-versions-after-90d"
    action      = "DELETE"
    target      = "previous-object-versions"
    is_enabled  = true
    time_amount = "90"
    time_unit   = "DAYS"
  }

  depends_on = [oci_identity_policy.tofu_state]
}

resource "oci_budget_budget" "tenancy_guardrail" {
  compartment_id = local.tenancy_ocid
  amount         = 1
  reset_period   = "MONTHLY"
  target_type    = "COMPARTMENT"
  targets        = [local.tenancy_ocid]
  display_name   = "homelab-always-free-guardrail"
  description    = "Tenancy-wide $1 monthly guardrail budget to alert on any non-Always-Free spend."
}

locals {
  budget_alert_rules = {
    actual_nonzero = {
      display_name = "actual-spend-over-zero"
      type         = "ACTUAL"
      message      = "OCI tenancy actual monthly spend has exceeded $0.01 (1% of the $1 Always Free guardrail budget)."
    }
    forecast_nonzero = {
      display_name = "forecast-spend-over-zero"
      type         = "FORECAST"
      message      = "OCI tenancy forecasted monthly spend has exceeded $0.01 (1% of the $1 Always Free guardrail budget)."
    }
  }
}

moved {
  from = oci_budget_alert_rule.actual_nonzero
  to   = oci_budget_alert_rule.this["actual_nonzero"]
}

moved {
  from = oci_budget_alert_rule.forecast_nonzero
  to   = oci_budget_alert_rule.this["forecast_nonzero"]
}

resource "oci_budget_alert_rule" "this" {
  for_each = local.budget_alert_rules

  budget_id      = oci_budget_budget.tenancy_guardrail.id
  display_name   = each.value.display_name
  type           = each.value.type
  threshold      = 1
  threshold_type = "PERCENTAGE"
  recipients     = data.sops_file.oci.data["budget_alert_email"]
  message        = each.value.message
}
