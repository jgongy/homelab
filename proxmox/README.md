# Proxmox VE IaC

Declarative management for the 6-node Proxmox VE `9.1.7` cluster (`beelink-eq14-1`, `beelink-eq14-2`, `hp-prodesk-600-1`, `hp-prodesk-600-2`, `hp-prodesk-600-3`, `hp-envy`) at `https://proxmox.internal.jackie.gg/`.

## Architecture & Workflow Split

- **`proxmox/ansible/`** manages bare-metal Debian / Proxmox host OS configuration via SSH (`bootstrap.yaml` imports all five sub-playbooks):
  - `apt.yaml` configures APT repositories in `/etc/apt/sources.list.d/` (`debian` `trixie` + `trixie-updates`, `debian-security` `trixie-security`, `pve-no-subscription`, `ceph-squid` `no-subscription`, and disabled `pve-enterprise`).
  - `packages.yaml` installs base utilities (`vim`, `curl`, `gnupg-agent`, `tmux`, `sudo`, `networkd-dispatcher`, `smartmontools`) and Intel/AMD CPU microcode.
  - `system.yaml` converges the SOPS-managed `root` OS password hash (`proxmox/secrets/hosts.sops.yaml`), provisions the non-root `admin` OS user (`sudo`, SSH key auth, locked password), restricts `/etc/pve/priv/authorized_keys` to active Proxmox cluster nodes, configures ZFS ARC max memory caps (`/etc/modprobe.d/zfs.conf`), prefers `10.0.0.1` in `chrony`, ensures `chrony` and `smartmontools` run, hardens SSH (`PermitRootLogin no` globally, `PermitRootLogin prohibit-password` restricted to loopback and cluster node IPs `10.0.1.201`–`10.0.1.206`, password auth disabled), and installs the shared cloud-init QEMU guest agent vendor snippet.
  - `laptops.yaml` prevents lid-close suspend on `hp-envy` via `/etc/systemd/logind.conf.d/99-ignore-lid.conf`.
  - `wan-bridge.yaml` disables host IPv6 on `vmbr1` for the WAN pass-through nodes (`beelink-eq14-1`, `beelink-eq14-2`).
- **`proxmox/opentofu/cluster/`** declaratively manages Proxmox API cluster and node configuration via `bpg/proxmox` using ephemeral OpenBao KV v2 credentials (`infra/proxmox/iac-cluster`):
  - Cluster options (`cluster.tf`), storage (`local` & `local-zfs` in `storage.tf`), HA resource & PVE 9.1 affinity rules (`ha.tf`), ZFS replication (`replication.tf`), 12-hour OPNsense backup jobs (`backups.tf`), Proxmox RBAC roles/groups/users/ACLs (`opentofu@pve`, `cert-sync@pve`, `omni@pve`, `admin@pve` in `rbac.tf`), and per-node DNS & timezone (`nodes.tf`).
- **`proxmox/opentofu/network/`** manages host Linux bridges (`vmbr0` on all 6 nodes, `vmbr1` on `beelink-eq14-1` and `beelink-eq14-2` in `bridges.tf`) and management VLAN interfaces (`vmbr0.99` on VLAN 99 in `vlans.tf`) using `infra/proxmox/iac-cluster`.
  - Kept in a separate OpenTofu state from `cluster/` with `lifecycle { prevent_destroy = true }` so day-to-day cluster changes never risk touching or reloading live management/Corosync/WAN interfaces.
- **`proxmox/opentofu/sdn/`** manages Proxmox SDN VXLAN zones (`vpczone` in `zones.tf`), VNets (`vpctrunk` in `vnets.tf`), and SDN controller application (`apply.tf`) using `infra/proxmox/iac-cluster`.
  - Kept separate from `network/` so SDN changes never risk reloading live host `vmbr0`/`vmbr0.99` bridges.
- **`proxmox/autoinstaller/`** reproducibly builds unattended Proxmox VE `9.3-1` ZFS installation ISOs (`pve-9.3-auto-nvme.iso` and `pve-9.3-auto-sata.iso`) plus a Ventoy config (`ventoy/ventoy.json`) that work offline and across both mini-PCs and laptops.
- **`cert-sync/configs/proxmox-cert-sync.service.j2`** deploys TLS certificates to all 6 Proxmox nodes at runtime using the scoped `cert-sync@pve!tls` API token.

---

## Privilege Separation & Bootstrap Prerequisite (`iac-cluster@pve`)

Proxmox OpenTofu automation uses two separate accounts so VM provisioning never carries cluster/RBAC mutation rights and never hits a circular dependency on OpenBao:

1. **`opentofu@pve!provider`** (stored in `opentofu/proxmox.sops.yaml`):
   - Used by all VM OpenTofu stacks (`openbao/opentofu/`, `cert-sync/opentofu/`, `certmate/opentofu/`, `network-routing/opentofu/`, `tailscale/opentofu/`, `technitium/opentofu/`).
   - Because `openbao/opentofu/` creates the OpenBao cluster itself, VM stacks intentionally read `proxmox.sops.yaml` instead of OpenBao to avoid bootstrap circularity.
   - Its `OpenTofu` role omits `Sys.Modify` and `User.Modify`.
2. **`iac-cluster@pve!provider`** (stored in OpenBao KV v2 at `infra/proxmox/iac-cluster`):
   - Created out-of-band on Proxmox with the `IacCluster` role and privilege separation (`--privsep 1`).
   - Read at runtime via `ephemeral "vault_kv_secret_v2"` in `proxmox/opentofu/{cluster,network}/providers.tf` so the API token is never written to `terraform.tfstate`.

### Re-populating `infra/proxmox/iac-cluster` After a Rebuild

1. On a Proxmox node (`ssh admin@10.0.1.201` + `sudo`), create the role, user, ACLs, and token if absent:
   ```bash
   pveum role add IacCluster -privs "Datastore.Allocate,Datastore.Audit,Group.Allocate,Mapping.Audit,Mapping.Modify,Mapping.Use,Permissions.Modify,Pool.Allocate,Pool.Audit,Realm.AllocateUser,SDN.Allocate,SDN.Audit,SDN.Use,Sys.Audit,Sys.Console,Sys.Modify,User.Modify,VM.Audit,VM.Backup,VM.Replicate"
   pveum user add iac-cluster@pve -comment "Declarative OpenTofu Proxmox cluster management"
   pveum aclmod / -user iac-cluster@pve -role IacCluster -propagate 1
   pveum user token add iac-cluster@pve provider -privsep 1
   pveum aclmod / -token 'iac-cluster@pve!provider' -role IacCluster -propagate 1
   ```
2. Store the token in OpenBao's `infra/` KV v2 engine (`https://openbao.internal.jackie.gg`):
   ```bash
   export BAO_ADDR="https://openbao.internal.jackie.gg"
   bao kv put infra/proxmox/iac-cluster \
     endpoint="https://proxmox.internal.jackie.gg/" \
     api_token="iac-cluster@pve!provider=<secret>" \
     insecure="false"
   ```

---

## Usage

### OpenTofu (`proxmox/opentofu/{cluster,network}/`)

Run from `/Users/jackie/github/homelab` (decrypts `openbao/secrets/cluster_approle.sops.yaml` locally via `sops-age-key` and `pinentry-mac` to read `infra/proxmox/iac-cluster`). Apply `network/` intentionally and inspect plans carefully before approving any interface reload on live cluster hosts:

```bash
./scripts/tofu.py -chdir=proxmox/opentofu/cluster init
./scripts/tofu.py -chdir=proxmox/opentofu/cluster plan
./scripts/tofu.py -chdir=proxmox/opentofu/cluster apply

./scripts/tofu.py -chdir=proxmox/opentofu/network init
./scripts/tofu.py -chdir=proxmox/opentofu/network plan
```

### Web UI & VM OpenTofu Access

- `rbac.tf` declares `admin@pve` with the `Administrator` role on `/` (`password` omitted so no credentials enter `terraform.tfstate`). Set or rotate its cluster-synced password out-of-band via `ssh admin@10.0.1.201 'sudo pveum passwd admin@pve'` and enroll TOTP/WebAuthn 2FA in the Proxmox Web UI; keep `root@pam` enabled with 2FA as a break-glass account.
- VM OpenTofu stacks (`opentofu/proxmox.sops.yaml`) connect as `admin` over SSH (`sudo`) for operations requiring host file uploads.

### Ansible (`proxmox/ansible/`)

Run from `/Users/jackie/github/homelab/proxmox/ansible`:

```bash
# Initial bootstrap on freshly installed nodes before the admin user exists
/Users/jackie/.venv/ansible/bin/ansible-playbook -i hosts.yaml -u root --tags users bootstrap.yaml

# Dry-run check across all 6 Proxmox hosts (connects as admin)
/Users/jackie/.venv/ansible/bin/ansible-playbook -i hosts.yaml --check --diff bootstrap.yaml

# Apply host OS configuration (connects as admin)
/Users/jackie/.venv/ansible/bin/ansible-playbook -i hosts.yaml bootstrap.yaml

# Lint
PATH="/Users/jackie/.venv/ansible/bin:$PATH" ansible-lint --profile production
```

---

## Unattended Ventoy USB (`proxmox/autoinstaller/`)

> [!NOTE]
> **Status: Untested end-to-end.** The answer profiles pass `proxmox-auto-install-assistant` validation and both ISOs build cleanly, but a full bare-metal installation and first-boot cycle has not yet been verified. A wired or USB Ethernet adapter matching `ID_NET_NAME_MAC = "enx*"` is currently required during install.

Reproducibly generates zero-prompt Proxmox VE `9.3-1` single-disk ZFS ISOs using `proxmox-auto-install-assistant` inside a `debian:trixie-slim` Podman/Docker container:

- **`pve-9.3-auto-nvme.iso`** *(Ventoy 5s auto-boot default, Normal mode)* — matches internal NVMe (`ID_PATH = "*-nvme-*"`), safe on multi-disk ProDesks (`sda` untouched) and NVMe laptops.
- **`pve-9.3-auto-sata.iso`** — matches internal SATA (`ID_BUS = "ata"`), for SATA-only laptops (excludes USB sticks).
- **`proxmox-ve_9.3-1.iso`** — stock interactive fallback (eMMC or custom disk layouts).

### 1. One-Time Ventoy USB Initialization (Linux / Proxmox Host)

Ventoy's CLI installer is Linux-only. Initialize a blank USB drive once in GPT/UEFI mode from a Linux host (e.g., an existing Proxmox node; double-check `/dev/sdX` before running):

```bash
# On Linux (replaces all data on /dev/sdX):
sudo ./Ventoy2Disk.sh -i -g /dev/sdX
```

> [!WARNING]
> Always boot Proxmox VE 9 ISOs in Ventoy **Normal mode** (never GRUB2 mode) to avoid the PVE 9 `rdinit=/vtoy/vtoy` kernel panic on first boot. `ventoy/ventoy.json` already leaves Normal mode active.

### 2. Build & Copy ISOs (macOS)

From `/Users/jackie/github/homelab`:

```bash
task -d proxmox lint
task -d proxmox autoinstaller:build
task -d proxmox autoinstaller:copy -- /Volumes/Ventoy
```

Building decrypts `root_password_hash` from `proxmox/secrets/hosts.sops.yaml` into a `0700` temporary working dir cleaned up automatically on exit; `proxmox/autoinstaller/build/` is gitignored.

### 3. Install & First-Boot Behavior

- **Offline install (Option B):** Uses staging static IP `10.0.1.250/23` on `vmbr0.99` (`vid = 99`, matching wired/USB Ethernet `ID_NET_NAME_MAC = "enx*"`), writes `root` password + `~/.ssh/id_rsa.pub`, installs single-disk ZFS `rpool`, and **powers off** when done (`reboot-mode = "power-off"`) so unplugging the USB avoids a reinstall loop.
- **First boot (`first-boot.sh`):** Detects laptops/convertibles automatically (`99-ignore-lid.conf` + `consoleblank=60`), creates `admin` with SSH key + passwordless `sudo`, enables `pve-no-subscription` / disables `pve-enterprise`, and probes `10.0.0.1`:
  - **OPNsense reachable (VLAN 99 trunk):** switches `vmbr0.99` to DHCP + IPv6 SLAAC (`ifreload -a`).
  - **OPNsense unreachable (cold-start DR):** keeps `10.0.1.250/23` static on `vmbr0.99` for direct SSH access.

### 4. Post-Install Cluster Join

1. Connect the node to a Management VLAN 99 trunk port, boot it (unplugging the USB first), and SSH in via its VLAN 99 DHCP IP (or `10.0.1.250` during cold-start recovery).
2. Assign the node's permanent hostname and static IP in `proxmox/ansible/hosts.yaml` and `proxmox/opentofu/network/locals.tf` (plus `proxmox/opentofu/cluster/locals.tf`).
3. Join the Proxmox cluster (`pvecm add 10.0.1.201`), then converge OS & cluster config:
   ```bash
   task -d proxmox ansible:bootstrap
   task -d proxmox apply:network
   task -d proxmox apply:cluster
   ```
