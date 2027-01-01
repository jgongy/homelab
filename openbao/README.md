# OpenBao Operations

## Post-Reboot Recovery (Operator + Cluster)

Because `operator-00` uses Shamir sealing (one unseal key encrypted with SOPS PQ `age` in `openbao/secrets/operator-00_unseal.sops.yaml`), unseal the operator node after a power outage or reboot:

```bash
task openbao:operator:unseal
```

This decrypts the operator unseal key via SOPS (`sops-age-key`), unseals `operator-00` over HTTPS without exposing the key on process command lines, verifies `operator.openbao.internal.jackie.gg`, and waits for `node-00..02` to auto-unseal via Transit and return healthy behind OVN Load Balancers.

If the `720h` periodic Transit autounseal token expired during an extended (>30-day) outage, re-run `task openbao:bootstrap` (or `openbao/ansible/openbao/bootstrap.yaml`) to mint a fresh SOPS-encrypted token via AppRole and restart the cluster nodes.

---

## Break-Glass Access

When Authentik or `kube-platform` is unavailable, automation continues using the SOPS-encrypted AppRole credentials under `openbao/secrets/cluster_approle.sops.yaml` and `openbao/secrets/operator_approle.sops.yaml`.

If an operation requires a root token (which `admin` / `operator-admin` deny, such as `sys/raw/*` or `sys/rekey*`), generate a temporary root token using your SOPS-encrypted recovery/unseal key (`openbao/secrets/node-00_recovery.sops.yaml` or `openbao/secrets/operator-00_unseal.sops.yaml`) and a one-time password (`-generate-otp`), then revoke it immediately afterward:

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
