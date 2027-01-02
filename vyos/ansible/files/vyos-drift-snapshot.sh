#!/usr/bin/env bash
set -euo pipefail
umask 0022

STATE_DIR="/run/vyos-drift"
CONFIG_FILE="${STATE_DIR}/base-config.txt"
EPOCH_FILE="${STATE_DIR}/snapshot-epoch"
LOCK_FILE="/run/vyos-drift-snapshot.lock"
VRRP_SENTINEL="/run/vrrp-ha-master"

sync_snapshot() {
  mkdir -p "${STATE_DIR}"
  exec 9>"${LOCK_FILE}"
  flock 9

  local raw_tmp sanitized_tmp epoch_tmp attempt
  raw_tmp="$(mktemp "${STATE_DIR}/.raw.XXXXXX")"
  sanitized_tmp="$(mktemp "${STATE_DIR}/.base.XXXXXX")"
  epoch_tmp="$(mktemp "${STATE_DIR}/.epoch.XXXXXX")"
  trap 'rm -f "${raw_tmp:-}" "${sanitized_tmp:-}" "${epoch_tmp:-}"' RETURN

  local ok=0
  for attempt in 1 2 3; do
    if /opt/vyatta/bin/vyatta-op-cmd-wrapper show configuration commands >"${raw_tmp}" 2>/dev/null && [[ -s "${raw_tmp}" ]]; then
      ok=1
      break
    fi
    sleep 1
  done
  if [[ "${ok}" -ne 1 ]]; then
    echo "ERROR: failed to read VyOS running configuration commands" >&2
    return 1
  fi

  # Strip all secret-bearing subtrees and credential fields on-router so secrets never enter the snapshot or leave VyOS.
  awk '
    /^set interfaces wireguard / { next }
    /^set service dns dynamic / { next }
    /encrypted-password|pre-shared-secret|preshared-key|private-key|api-key/ { next }
    /(^| )secret( |$)/ { next }
    { print }
  ' "${raw_tmp}" >"${sanitized_tmp}"

  chmod 0644 "${sanitized_tmp}"
  date -u +%s >"${epoch_tmp}"
  chmod 0644 "${epoch_tmp}"

  mv -f "${sanitized_tmp}" "${CONFIG_FILE}"
  mv -f "${epoch_tmp}" "${EPOCH_FILE}"
  rm -f "${raw_tmp}"
  trap - RETURN
}

svc_active() {
  if systemctl is-active --quiet "$1" 2>/dev/null; then
    echo 1
  else
    echo 0
  fi
}

dump_snapshot() {
  local vrrp_master=0
  if [[ "$(ip -4 addr show dev eth0.99 2>/dev/null || true)" == *"inet 10.0.0.1/"* ]]; then
    vrrp_master=1
  fi
  local vrrp_sentinel=0
  if [[ -f "${VRRP_SENTINEL}" ]]; then
    vrrp_sentinel=1
  fi
  local snapshot_epoch=0
  if [[ -r "${EPOCH_FILE}" ]]; then
    snapshot_epoch="$(tr -d ' \t\r\n' <"${EPOCH_FILE}")"
  fi

  printf 'hostname=%s\n' "$(hostname -s)"
  printf 'snapshot_epoch=%s\n' "${snapshot_epoch}"
  printf 'vrrp_master=%s\n' "${vrrp_master}"
  printf 'vrrp_sentinel=%s\n' "${vrrp_sentinel}"
  printf 'svc_keepalived=%s\n' "$(svc_active keepalived.service)"
  printf 'svc_kea=%s\n' "$(svc_active isc-kea-dhcp4-server.service)"
  printf 'svc_conntrackd=%s\n' "$(svc_active conntrackd.service)"
  printf 'svc_frr=%s\n' "$(svc_active frr.service)"
  printf 'svc_incus_agent=%s\n' "$(svc_active incus-agent.service)"
  printf -- '---BASE-CONFIG---\n'
  if [[ -r "${CONFIG_FILE}" ]]; then
    cat "${CONFIG_FILE}"
  fi
}

action="${1:-}"
if [[ -z "${action}" && "${0##*/}" == "99-vyos-drift-snapshot" ]]; then
  action="hook"
fi

case "${action}" in
  hook)
    if [[ "${EUID}" -ne 0 ]]; then
      exec sudo -n /config/scripts/vyos-drift-snapshot.sh hook
    fi
    # Detach from VyOS commit post-hooks so vyos-configd releases its commit lock before show configuration runs.
    mkdir -p "${STATE_DIR}"
    nohup /bin/bash -c 'sleep 2 && /config/scripts/vyos-drift-snapshot.sh sync' >"${STATE_DIR}/hook.log" 2>&1 </dev/null &
    ;;
  sync|boot)
    if [[ "${EUID}" -ne 0 ]]; then
      exec sudo -n /config/scripts/vyos-drift-snapshot.sh "${action}"
    fi
    sync_snapshot
    ;;
  dump)
    dump_snapshot
    ;;
  *)
    echo "Usage: $0 {sync|boot|hook|dump}" >&2
    exit 2
    ;;
esac
