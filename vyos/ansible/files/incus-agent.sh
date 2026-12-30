#!/usr/bin/env bash
set -euo pipefail

AGENT_LABEL_DEV="/dev/disk/by-label/incus-agent"

# No-op on non-Incus hypervisors that do not attach the agent:config CD-ROM.
if [[ ! -b "${AGENT_LABEL_DEV}" ]]; then
  exit 0
fi

changed=0
modprobe vmw_vsock_virtio_transport 2>/dev/null || true

if [[ ! -f /usr/lib/systemd/system/incus-agent.service && \
      ! -f /lib/systemd/system/incus-agent.service && \
      ! -f /etc/systemd/system/incus-agent.service ]]; then
  MNT_DIR=$(mktemp -d /run/incus-agent-cd.XXXXXX)
  cleanup() {
    umount "${MNT_DIR}" >/dev/null 2>&1 || true
    rmdir "${MNT_DIR}" >/dev/null 2>&1 || true
  }
  trap cleanup EXIT

  mount -o ro "${AGENT_LABEL_DEV}" "${MNT_DIR}"
  (cd "${MNT_DIR}" && sh ./install.sh)
  changed=1
fi

if ! systemctl is-active --quiet incus-agent.service; then
  systemctl start incus-agent.service
  changed=1
fi

if [[ "${changed}" -eq 1 ]]; then
  echo "CHANGED"
fi
