# OPNsense IaC

Declarative management for OPNsense (`https://router.internal.jackie.gg`).

## Architecture & Workflow Split

- **`opnsense/ansible/`** manages OPNsense service accounts, installed plugins, and core/plugin service settings via the OPNsense REST API (`bootstrap.yaml` imports all eight sub-playbooks in dependency order):
  - `opnsense/users.yaml` reconciles `opnsense_managed_users`:
    - `cert-sync` (`page-system-certmanager,page-status-services`) for runtime TLS deployment on `cert-sync-00`.
    - `iac-firewall` (scoped to firewall rules, aliases, categories, and NAT privileges) for `opnsense/opentofu/firewall/`.
    - `iac-interfaces` (`page-firewall-virtualipaddress-edit,page-interfaces-vlan-edit`) for `opnsense/opentofu/interfaces/`.
    - `iac-dhcp` (`page-dhcp-kea-v4,page-dhcp-kea-v6`) for `opnsense/opentofu/dhcp/`.
    - `iac-bgp` (`page-routing`) for `opnsense/opentofu/bgp/`.
    - `iac-wireguard` (`page-wireguard-config,page-wireguard-diagnostics`) for `opnsense/opentofu/wireguard/`.
    - Unlisted users such as `admin` and `iac-admin` are not modified or removed.
  - `opnsense/plugins.yaml` reconciles installed `os-*` plugins against the `opnsense_plugins` allowlist in `opnsense/vars.yaml` (`os-crowdsec`, `os-ddclient`, `os-frr`, `os-qemu-guest-agent`, `os-udpbroadcastrelay`).
  - `opnsense/ddclient.yaml` configures `os-ddclient` dual-stack IPv4 and IPv6 dynamic DNS settings and Porkbun updates (`/api/dyndns/*`) when `infra/opnsense/ddclient` is populated in OpenBao.
  - `opnsense/kea.yaml` configures Kea DHCPv4 and DHCPv6 general settings (`/api/kea/dhcpv4/*`, `/api/kea/dhcpv6/*`).
  - `opnsense/radvd.yaml` manages Router Advertisement Daemon entries (`/api/radvd/settings/*`).
  - `opnsense/udpbroadcastrelay.yaml` manages UDP Broadcast Relay instances (`/api/udpbroadcastrelay/settings/*`).
  - `opnsense/crowdsec.yaml` configures CrowdSec agent, LAPI, and firewall bouncer settings (`/api/crowdsec/general/*`).
  - `opnsense/frr.yaml` configures FRR general settings (`/api/quagga/general/*`), BGP global settings (`/api/quagga/bgp/*`), and IPv6 BGP neighbor address-family reconciliation (`family = "ipv6"`). (Temporary workaround until `browningluke/opnsense` supports FRR singletons and neighbor `family` natively via upstream PRs `#147` and `opnsense-go#78`/`#102`; remove once migrated to `opnsense/opentofu/bgp/`.)
- **`opnsense/opentofu/interfaces/`** declaratively manages VLAN interfaces (`vlans.tf`) and IPv6 ULA IP alias VIPs (`vips.tf`) via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-interfaces`).
- **`opnsense/opentofu/dhcp/`** declaratively manages Kea DHCPv4 subnets (`subnets.tf`) and static reservations (`reservations.tf`) via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-dhcp`).
- **`opnsense/opentofu/firewall/`** declaratively manages firewall categories, aliases, per-interface & floating filter rules (`rules/` child module), and port-forward NAT via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-firewall`).
- **`opnsense/opentofu/bgp/`** declaratively manages FRR BGP prefix-lists (`prefixlists.tf`) and peers (`neighbors.tf`) via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-bgp`).
- **`opnsense/opentofu/vm/`** declaratively manages the `opnsense-0` (`vm:125`) Proxmox VM hardware (CPU, memory, disk, boot order, pinned NIC MAC addresses, and Proxmox delete protection) via `bpg/proxmox` using `opentofu/proxmox.sops.yaml` (zero OpenBao dependency), with `prevent_destroy = true`, `ignore_changes = [node_name]` for Proxmox HA, and `reboot_after_update = false` (pending CPU or memory changes apply on a Proxmox VM Reboot or Stop and Start, not an in-guest soft reboot).
- **`opnsense/opentofu/wireguard/`** declaratively manages WireGuard daemon settings, the `road-warrior` server (`wg0`), and client peers (`wireguard.tf`) via `browningluke/opnsense` using ephemeral OpenBao KV v2 credentials (`infra/opnsense/iac-wireguard`) and WireGuard keys (`infra/opnsense/wireguard`).
- **OpenBao KV v2 (`infra/cert-sync/opnsense`)** holds `api_key` and `api_secret` for the OPNsense `cert-sync` user, templated at runtime by OpenBao Agent into `/etc/cert-sync/opnsense/auth/curl.conf` on `cert-sync-00` for automated WebGUI TLS certificate sync.

---

## Manual Bootstrap Prerequisite (`iac-admin`)

The OPNsense bootstrap control-plane account (`iac-admin`) was created **manually out-of-band** so OpenBao AppRole automation can authenticate to OPNsense without storing `iac-admin` API credentials in git or SOPS:

1. **OPNsense user**: `iac-admin` was created in **System → Access → Users** with `All pages` (`*`) privileges, a scrambled password, `/sbin/nologin` shell, and an API key pair.
2. **OpenBao KV v2 secrets** (all read at runtime via `ephemeral "vault_kv_secret_v2"` in OpenTofu or AppRole login in Ansible so credentials are never written to `terraform.tfstate`):
   - `infra/opnsense/iac-admin`: bootstrap admin credentials used by `opnsense/ansible/`.
   - `infra/opnsense/iac-interfaces`: API credentials generated for `iac-interfaces` (`opnsense/opentofu/interfaces/`).
   - `infra/opnsense/iac-dhcp`: API credentials generated for `iac-dhcp` (`opnsense/opentofu/dhcp/`).
   - `infra/opnsense/iac-firewall`: API credentials generated for `iac-firewall` (`opnsense/opentofu/firewall/`).
   - `infra/opnsense/iac-bgp`: API credentials generated for `iac-bgp` (`opnsense/opentofu/bgp/`).
   - `infra/opnsense/iac-wireguard`: API credentials generated for `iac-wireguard` (`opnsense/opentofu/wireguard/`).
   - `infra/opnsense/ddclient`: Porkbun API credentials (`api_key` and `secret_api_key`) used by `opnsense/ansible/opnsense/ddclient.yaml`.
   - `infra/opnsense/wireguard`: WireGuard server keypair and peer keys (`server_private_key`, `server_public_key`, `macbook_public_key`, and `macbook_psk`) read by `opnsense/opentofu/wireguard/`.

### OpenTofu / Terraform Lifecycle Note

- **Normal `tofu apply` in `openbao/configuration/` will NOT delete or overwrite secrets under `infra/`**. OpenTofu manages only the `vault_mount.infra` engine itself, not individual secrets stored inside `infra/`.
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

### OpenTofu (`opnsense/opentofu/{vm,interfaces,dhcp,firewall,bgp,wireguard}/`)

Run from `/Users/jackie/github/homelab` (using `opentofu/proxmox.sops.yaml` for `vm` and `openbao/secrets/cluster_approle.sops.yaml` for the OPNsense API stacks, decrypted locally via `sops-age-key` and `pinentry-mac`):

```bash
for stack in vm interfaces dhcp firewall bgp wireguard; do
  ./scripts/tofu.py -chdir="opnsense/opentofu/${stack}" init
  ./scripts/tofu.py -chdir="opnsense/opentofu/${stack}" plan
done
```

### Ansible (`opnsense/ansible/`)

Run from `/Users/jackie/github/homelab/opnsense/ansible` (decrypts `openbao/secrets/cluster_approle.sops.yaml` locally via `sops-age-key` and `pinentry-mac`):

```bash
# Reconcile users, plugins, and OPNsense service settings
/Users/jackie/.venv/ansible/bin/ansible-playbook bootstrap.yaml

# Or run any workflow independently
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/users.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/plugins.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/ddclient.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/kea.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/radvd.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/udpbroadcastrelay.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/crowdsec.yaml
/Users/jackie/.venv/ansible/bin/ansible-playbook opnsense/frr.yaml

# Lint
PATH="/Users/jackie/.venv/ansible/bin:$PATH" ansible-lint --profile production
```
