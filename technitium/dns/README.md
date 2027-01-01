# Technitium DNS-as-Code (octoDNS)

Declarative DNS zone and record management for `technitium-00` (`10.0.53.5`) and `technitium-01` (`10.0.53.6`) using **octoDNS**, `octodns-technitiumdns`, and `go-task`.

Server installation, `Query Logs (MySQL)`, Hagezi PRO blocklist, `octodns` user/permissions, and future TSIG keys are managed separately in [`../ansible/`](../ansible/bootstrap.yaml).

## Initial Setup

1. Install Python 3.13 dependencies locally:
   ```bash
   task dns:deps
   ```
2. Populate your shared Technitium `admin` password in [`../secrets.sops.yaml`](../secrets.sops.yaml):
   ```bash
   sops technitium/secrets.sops.yaml
   ```
3. Run the Ansible configuration play to create the least-privilege `octodns` user (`Zones` View/Modify/Delete) and populate [`secrets.sops.yaml`](./secrets.sops.yaml) automatically:
   ```bash
   task technitium:configure
   ```
   You can also verify the Ansible + API automation locally in Podman containers first:
   ```bash
   task technitium:test
   ```

## Day-2 Workflow

> [!WARNING]
> Always run `task dns:plan` and inspect the planned changes **before** running `task dns:apply`.

- **Offline YAML schema validation** (uses `env/.../validate` default; no passphrase prompt needed):
  ```bash
  task dns:validate
  ```
- **Dry-run plan** against both `technitium-00` and `technitium-01`:
  ```bash
  task dns:plan
  ```
- **Apply changes** to both nodes:
  ```bash
  task dns:apply
  ```
- **Dump live zones** from `technitium-00` into [`./zones/`](./zones/):
  ```bash
  task dns:dump
  ```

## Cold-Start Bootstrap (Zero DNS)

When rebuilding all DNS nodes from scratch before `openbao-agent` can resolve `mtls.openbao.internal.jackie.gg`, bootstrap zones on the first node over an SSH tunnel to localhost HTTP (`127.0.0.1:5380`) using its raw IP (`10.0.53.5` for `technitium-00` or `10.0.53.6` for `technitium-01`):

```bash
task dns:bootstrap TARGET=technitium-00
task dns:bootstrap TARGET=technitium-00 -- --doit
```

Once the first node has zones populated, run `technitium/ansible/technitium/tls.yaml` and resume normal HTTPS `task dns:plan` and `task dns:apply`.

## Adding a New Zone

1. Add the zone's YAML file under [`./zones/`](./zones/) (apex record `''`, `ALIAS` maps to Technitium `ANAME`).
2. Add the zone entry under `zones:` in [`config.yaml`](./config.yaml) with `sources: [config]` and `targets: [technitium-00, technitium-01]`.
3. Validate and dry-run before applying:
   ```bash
   task dns:validate && task dns:plan
   ```

## Migrating to Technitium v14 Native Clustering Later

If you enable Technitium v14 native clustering (primary on `technitium-00`, secondary on `technitium-01` over HTTPS/DANE-EE):

1. Back up zones in Git via `task dns:dump`, initialize the cluster on `technitium-00`, join `technitium-01`, and migrate zones into the Cluster Catalog zone.
2. In [`config.yaml`](./config.yaml):
   - Remove `technitium-01` from every zone's `targets:` list (and from `providers:`).
   - Update `technitium-00` to `scheme: https` and `port: 53443`.
3. Run `task dns:plan` to confirm zero unexpected diffs.
