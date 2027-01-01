#!/usr/bin/env bash
set -euo pipefail

LOCK="/run/nat64-pool4-sync.lock"
JOOL_INSTANCE="instance-100"
PORT_RANGE="1024-32767"

action="${1:-}"
if [[ -z "${action}" && "${0##*/}" == "99-nat64-pool4-sync" ]]; then
  action="sync"
fi
if [[ "${EUID}" -ne 0 && "${action}" == "sync" ]]; then
  exec sudo -n /config/scripts/nat64-pool4-sync.sh sync
fi

exec 9>"${LOCK}"
flock 9

has_jool_instance() {
  [[ "$(jool instance display --csv 2>/dev/null || true)" == *"${JOOL_INSTANCE}"* ]]
}

flush_pool4() {
  has_jool_instance || return 0
  jool -i "${JOOL_INSTANCE}" pool4 flush >/dev/null 2>&1 || true
}

sync_pool4() {
  local wan_v4 current_v4
  if [[ "$(ip -4 addr show dev eth0.99 2>/dev/null || true)" != *"inet 10.0.0.1/"* ]]; then
    flush_pool4
    return 0
  fi
  wan_v4="$(ip -4 -o addr show dev eth1 scope global 2>/dev/null | awk '{sub(/\/.*/, "", $4); print $4; exit}')"
  [[ -n "${wan_v4}" ]] || return 0
  has_jool_instance || return 0
  current_v4="$(jool -i "${JOOL_INSTANCE}" pool4 display --tcp --csv 2>/dev/null | awk -F, 'NR==2 {print $3; exit}')"
  if [[ "${current_v4}" == "${wan_v4}" ]]; then
    return 0
  fi
  jool -i "${JOOL_INSTANCE}" pool4 flush >/dev/null 2>&1 || true
  for proto in --tcp --udp --icmp; do
    jool -i "${JOOL_INSTANCE}" pool4 add "${proto}" "${wan_v4}" "${PORT_RANGE}" >/dev/null
  done
}

case "${action}" in
  sync)
    sync_pool4
    ;;
  flush)
    flush_pool4
    ;;
  *)
    echo "Usage: $0 {sync|flush}" >&2
    exit 2
    ;;
esac
