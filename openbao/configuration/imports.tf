# Adopt Day-0 bootstrap policies and mounts created by Ansible.
import {
  to = vault_policy.cluster_admin
  id = "admin"
}

import {
  to = vault_mount.cluster_pki
  id = "pki"
}

import {
  to       = vault_policy.operator_admin
  id       = "operator-admin"
  provider = vault.operator
}

import {
  to       = vault_policy.operator_autounseal
  id       = "autounseal"
  provider = vault.operator
}
