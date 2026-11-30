# OPNsense IaC

Declarative management for OPNsense (`https://router.internal.jackie.gg`).

## Architecture & Workflow Split

- **`opnsense/ansible/`** manages OPNsense service accounts and installed plugins via the OPNsense REST API (`bootstrap.yaml` imports both sub-playbooks):
  - `opnsense/users.yaml` reconciles `opnsense_managed_users`:
    - `cert-sync` (scoped to `page-system-certmanager,page-status-services`) for runtime TLS deployment on `cert-sync-00`.
    - `iac-firewall` (scoped to firewall rules, aliases, categories, and NAT privileges) for declarative OpenTofu firewall management.
    - Unlisted users such as `admin` and `iac-admin` are not modified or removed.
  - `opnsense/plugins.yaml` reconciles installed `os-*` plugins against the `opnsense_plugins` allowlist in `opnsense/vars.yaml` (`os-crowdsec`, `os-frr`, `os-isc-dhcp`, `os-qemu-guest-agent`, `os-udpbroadcastrelay`).
- **`opnsense/opentofu/firewall/`** declaratively manages OPNsense firewall categories, aliases, per-interface & floating filter rules (`rules/` child module), and port-forward NAT via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-firewall`).
- **`cert-sync/secrets/cert-sync.sops.yaml`** holds the SOPS-encrypted `opnsense_api_key` and `opnsense_api_secret` used at runtime by the `opnsense-sync` service on `cert-sync-00` for automated WebGUI TLS certificate sync.
- Additional subsystems (network configuration, interfaces, routing) can be added as sibling stacks under `opnsense/opentofu/`.

---

## Manual Bootstrap Prerequisite (`iac-admin`)

The OPNsense bootstrap control-plane account (`iac-admin`) was created **manually out-of-band** so OpenBao AppRole automation can authenticate to OPNsense without storing `iac-admin` API credentials in git or SOPS:

1. **OPNsense user**: `iac-admin` was created in **System → Access → Users** with `All pages` (`*`) privileges, a scrambled password, `/sbin/nologin` shell, and an API key pair.
2. **OpenBao KV v2 secrets**:
   - `infra/opnsense/iac-admin`: `api_key` and `api_secret` written manually to OpenBao's `infra/` KV v2 engine (`openbao/configuration/cluster.tf`, `vault_mount.infra`) and referenced at API v1 path `infra/data/opnsense/iac-admin` by `opnsense_iac_secret_path` in `opnsense/ansible/opnsense/vars.yaml`.
   - `infra/opnsense/iac-firewall`: `api_key` and `api_secret` generated via `/api/auth/user/add_api_key/iac-firewall` and stored in OpenBao `infra/` for `opnsense/opentofu/firewall/` (read as an `ephemeral "vault_kv_secret_v2"` resource so credentials are never written to `terraform.tfstate`).

### OpenTofu / Terraform Lifecycle Note

- **Normal `tofu apply` in `openbao/configuration/` will NOT delete or overwrite `infra/data/opnsense/iac-admin`**. OpenTofu manages only the `vault_mount.infra` engine itself, not individual secrets stored inside `infra/`.
- **Exception**: Destroying or forcing replacement of `vault_mount.infra` (e.g., running `tofu destroy`, removing `vault_mount.infra`, or changing its `path`/`type`) unmounts `infra/` and permanently wipes all secrets stored in it.
- Future OPNsense `browningluke/opnsense` OpenTofu configs and `opnsense/ansible/opnsense/users.yaml` will not remove `iac-admin` unless explicitly imported and destroyed.

### Re-populating `iac-admin` After a Rebuild

If OPNsense or OpenBao's `infra/` mount is rebuilt:

1. In OPNsense WebGUI (**System → Access → Users**), ensure `iac-admin` exists with a scrambled password, `/sbin/nologin`, `All pages` privileges, and generate a fresh API key/secret.
2. Store `api_key` and `api_secret` at KV v2 path `opnsense/iac-admin` under the `infra` engine in `https://openbao.internal.jackie.gg`:
   ```bash
   export BAO_ADDR="https://openbao.internal.jackie.gg"
   bao kv put infra/opnsense/iac-admin \
     api_key="<opnsense_api_key>" \
     api_secret="<opnsense_api_secret>"
   ```

---

## Usage

### OpenTofu (`opnsense/opentofu/firewall/`)

Run from `/Users/jackie/github/homelab` (uses `openbao/secrets/cluster_approle.sops.yaml` locally via `pinentry-mac` / GPG to read `infra/opnsense/iac-firewall`):

```bash
tofu -chdir=opnsense/opentofu/firewall init
tofu -chdir=opnsense/opentofu/firewall plan
tofu -chdir=opnsense/opentofu/firewall apply
```

### Ansible (`opnsense/ansible/`)

Run from `/Users/jackie/github/homelab/opnsense/ansible` (decrypts `openbao/secrets/cluster_approle.sops.yaml` locally via `pinentry-mac` / GPG):

```bash
# Reconcile both service users and plugins
/Users/jackie/.venv/ansible/bin/ansible-playbook bootstrap.yaml

# Or run each workflow independently
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/users.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/plugins.yaml

# Lint
/Users/jackie/.venv/ansible/bin/ansible-lint --profile production
```
