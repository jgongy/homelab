# Technitium DNS-as-Code (octoDNS)

Declarative DNS zone and record management for `technitium-00` (`10.0.53.5`) and `technitium-01` (`10.0.53.6`) via octoDNS (`octodns-technitiumdns`) and `go-task`. Server installation, query logging, blocklists, and `octodns` credentials live in [`../ansible/`](../ansible/bootstrap.yaml).

## Initial Setup

1. Install local dependencies: `task dns:deps`
2. Populate the shared Technitium `admin` password in [`../secrets.sops.yaml`](../secrets.sops.yaml) (`sops technitium/secrets.sops.yaml`).
3. Create the least-privilege `octodns` user and write [`secrets.sops.yaml`](./secrets.sops.yaml): `task technitium:configure` (or test in Podman first with `task technitium:test`).

## Day-2 Workflow

> [!WARNING]
> Always run `task dns:plan` and inspect planned changes before `task dns:apply`.

- `task dns:validate` — offline YAML schema check (uses `env/.../validate`, no passphrase prompt)
- `task dns:plan` — dry-run plan against both nodes
- `task dns:apply` — apply changes to both nodes
- `task dns:dump` — dump live zones from `technitium-00` into [`./zones/`](./zones/)

## Cold-Start Bootstrap (Zero DNS)

When rebuilding all DNS nodes before `openbao-agent` can resolve `mtls.openbao.internal.jackie.gg`, bootstrap zones on the first node over an SSH tunnel to localhost HTTP (`127.0.0.1:5380`) using its raw IP (`10.0.53.5` / `10.0.53.6`):

```bash
task dns:bootstrap TARGET=technitium-00
task dns:bootstrap TARGET=technitium-00 -- --doit
```

Once populated, run `technitium/ansible/technitium/tls.yaml` and resume normal `task dns:plan` / `task dns:apply`.

## Adding a New Zone

1. Add the zone YAML under [`./zones/`](./zones/) (apex `''`; `ALIAS` maps to Technitium `ANAME`).
2. Register the zone in [`config.yaml`](./config.yaml) (`sources: [config]`, `targets: [technitium-00, technitium-01]`).
3. Run `task dns:validate && task dns:plan`.
