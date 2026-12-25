# OpenBao Homelab Deployment

Two-tier OpenBao setup on Proxmox VE running as rootless Podman Quadlets (`ghcr.io/openbao/openbao-distroless:2.7.3`) on Debian 13 with `pasta` networking:

- **Operator (`operator-00`)**: Standalone Raft node fronted by HAProxy at `https://operator.openbao.internal.jackie.gg` (`443` → `8200`) providing the `transit` auto-unseal engine.
- **Cluster (`node-00..02`)**: 3-node Raft HA cluster fronted by HAProxy at `https://openbao.internal.jackie.gg` (port `8200` for API/Web UI traffic) and `https://mtls.openbao.internal.jackie.gg` (port `8202` for mTLS machine clients).

Root tokens on both tiers are **permanently revoked** during Day-0 bootstrap after configuring `approle` (`opentofu-admin`, SOPS-encrypted in `openbao/secrets/`). Ongoing configuration is managed declaratively by OpenTofu under `openbao/configuration/`.

---

## 1. Provision VMs (OpenTofu)

```bash
./scripts/tofu.py -chdir=openbao/opentofu init
./scripts/tofu.py -chdir=openbao/opentofu apply
```

---

## 2. Day-0 Bootstrap (Ansible)

Ansible installs rootless Podman (`podman-rootless.yaml`), pulls `ghcr.io/openbao/openbao-distroless:2.7.3`, configures a rootless user systemd `logrotate` timer (`openbao-logrotate.timer`) for declarative HCL file audit logging (`/var/log/openbao/audit.log`), pulls initial TLS certificates via the CertMate REST API into `/homelab/openbao/tls` (with `tls_auto_reload`; ongoing renewals are synced from OpenBao KV `certmate/` by containerized `openbao-agent` after configuration below), deploys `openbao.container` Quadlets under the `openbao` user, initializes/unseals `operator-00`, creates AppRole credentials, revokes both root tokens, mints a `720h` transit auto-unseal token, joins the 3 Raft nodes, and generates/signs three separate ECDSA P-384 Intermediate CAs **locally in memory** (`pki-tls/` for server TLS, `pki-mtls/` for client mTLS, and `pki-kube/` for Kubernetes workloads) via `community.crypto` + SOPS before importing each PEM bundle into `<mount>/issuers/import/bundle`.

```bash
/Users/jackie/.venv/ansible/bin/ansible-playbook \
  -i openbao/ansible/hosts.yaml \
  openbao/ansible/bootstrap.yaml
```

*(Ensure CertMate is healthy before running on fresh VMs, and unlock the SOPS PQ `age` agent via `sops-unlock` or `pinentry-mac` when prompted.)*

---

## 3. Day-1 Configuration & Web UI TOTP Self-Enrollment (OpenTofu)

Step 1 applies policies, KV v2 (`certmate/`, `infra/`, `kube-dmz/`, `kube-internal/`), split PKI CRL/URL config + roles (`pki-tls/` `openbao-self`, `pki-mtls/` per-service mTLS client roles), `cert/` mTLS auth roles, Userpass mounts + `admin` users (from SOPS-encrypted `openbao/secrets.sops.yaml`), Identity groups, login rate limits, and the TOTP MFA method. Because `enable_userpass_mfa` defaults to `true` (so Day-2 applies remain fail-closed), explicitly pass `-var="enable_userpass_mfa=false"` until `admin` has scanned the TOTP QR code (if forgotten, re-run with `-var="enable_userpass_mfa=false"` via the `opentofu-admin` AppRole to recover):

```bash
./scripts/tofu.py -chdir=openbao/configuration init
./scripts/tofu.py -chdir=openbao/configuration apply -var="enable_userpass_mfa=false"
```

Self-enroll the `admin` user in TOTP via the Web UI **before** enforcing MFA:

1. Retrieve the cluster `admin` password from `sops -d openbao/secrets.sops.yaml`.
2. Log into `https://openbao.internal.jackie.gg/ui/` using **Username** (`admin`).
3. Open **Access** → **Multi-factor authentication** → select the TOTP method (or use your user profile / MFA enrollment flow to generate your TOTP QR code) and scan the QR code into your authenticator app.

Step 2 enforces TOTP MFA on cluster Userpass logins:

```bash
./scripts/tofu.py -chdir=openbao/configuration apply
```

Step 3 enrolls and starts containerized `openbao-agent` on all OpenBao nodes for automated TLS certificate sync from OpenBao KV (`certmate/`):

```bash
/Users/jackie/.venv/ansible/bin/ansible-playbook \
  -i openbao/ansible/hosts.yaml \
  openbao/ansible/openbao/agent.yaml
```

---

## 4. Operations

### Logging In as Admin

- **Web UI**:
  - Cluster: `https://openbao.internal.jackie.gg/ui/` (`Username` method, password from `sops -d openbao/secrets.sops.yaml`, plus 6-digit TOTP code)
  - Operator: `https://operator.openbao.internal.jackie.gg/ui/` (`Username` method)
- **CLI (Cluster with TOTP via two-phase or single-phase MFA)**:
  ```bash
  export BAO_ADDR="https://openbao.internal.jackie.gg"
  bao login -method=userpass username=admin
  # Or single-phase login with the X-Vault-MFA header.
  TOTP_ID="$(./scripts/tofu.py -chdir=openbao/configuration output -raw cluster_totp_method_id)"
  curl -fsS -H "X-Vault-MFA: {\"${TOTP_ID}\": \"123456\"}" \
    -d '{"password": "<cluster_admin_password>"}' \
    "${BAO_ADDR}/v1/auth/userpass/login/admin" | jq -r '.auth.client_token'
  ```

### Inspecting Rootless Containers Over SSH

Invoke rootless `podman` and `systemctl --user` as the `openbao` user with its user runtime directory:

```bash
sudo -iu openbao sh -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) podman ps'
sudo -iu openbao sh -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user status openbao.service openbao-agent.service openbao-logrotate.timer'
```

### Rotating Admin Passwords

Admin passwords live encrypted in `openbao/secrets.sops.yaml`:

```bash
sops openbao/secrets.sops.yaml
./scripts/tofu.py -chdir=openbao/configuration apply
```

### Post-Reboot Recovery (Operator + Cluster)

Because `operator-00` uses Shamir sealing (one unseal key encrypted with SOPS PQ `age` in `openbao/secrets/operator-00_unseal.sops.yaml`), run the dedicated unseal task after a power outage or reboot:

```bash
task openbao:operator:unseal
```

This decrypts the operator unseal key via SOPS (`sops-age-key`), unseals `operator-00` over HTTPS without exposing the key on process command lines, verifies `operator.openbao.internal.jackie.gg`, and waits for `node-00..02` to auto-unseal via Transit and return healthy behind HAProxy.

If the `720h` periodic Transit autounseal token expired during an extended (>30-day) outage, re-run `task openbao:bootstrap` (or `openbao/ansible/openbao/bootstrap.yaml`) to mint a fresh SOPS-encrypted token via AppRole and restart the cluster nodes.

---

## 5. Break-Glass Root Token Generation

If an operation ever requires a root token (which `admin` / `operator-admin` deny, such as `sys/raw/*` or `sys/rekey*`), generate a temporary root token using your SOPS-encrypted recovery/unseal key and a one-time password (`-generate-otp`) and revoke it immediately afterward:

```bash
# Main cluster example (requires VAULT_ADDR / BAO_ADDR set).
bao operator generate-root -generate-otp
bao operator generate-root -init -otp="<OTP>"
# Enter the decrypted recovery key when prompted:
#   sops -d --extract '["recovery_key"]' openbao/secrets/node-00_recovery.sops.yaml
bao operator generate-root -nonce="<NONCE>"
bao operator generate-root -decode="<ENCODED_TOKEN>" -otp="<OTP>"
# Revoke when finished.
BAO_TOKEN="<ROOT_TOKEN>" bao token revoke -self
```

---

## 6. Testing (`molecule` + Podman and `ansible-lint`)

The Day-0 Ansible playbooks include a greenfield Podman integration test suite under `openbao/ansible/molecule/default/` using 4 systemd-enabled Debian Trixie containers running nested rootless OpenBao Podman Quadlets and completely isolated throwaway PQ `age`/SOPS/CA/TLS fixtures:

```bash
# Lint playbooks and Molecule scenario at the production profile.
PATH="/Users/jackie/.venv/ansible/bin:$PATH" ansible-lint --profile production \
  openbao/ansible/openbao/ openbao/ansible/molecule/default/

# Run full greenfield test (syntax -> create -> prepare -> converge -> idempotence -> verify -> destroy).
cd openbao/ansible && PATH="/Users/jackie/.venv/ansible/bin:$PATH" molecule test
```
