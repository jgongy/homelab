#!/usr/bin/env bash
set -euo pipefail
umask 0022

SENTINEL="/run/vrrp-ha-master"
LOCK="/run/vrrp-ha-transition.lock"
WAN_SERVICES=(
  dhclient@eth1.service
  dhcp6c@eth1.service
  radvd.service
  ddclient.service
)
GUARDED_UNITS=(
  "${WAN_SERVICES[@]}"
  avahi-daemon.service
  avahi-daemon.socket
)

has_vrrp_vip() {
  [[ "$(ip -4 addr show dev eth0.99 2>/dev/null || true)" == *"inet 10.0.0.1/"* ]]
}

has_wan_v4() {
  [[ "$(ip -4 addr show dev eth1 up scope global 2>/dev/null || true)" == *"inet "* ]]
}

has_wan_ll() {
  [[ "$(ip -6 addr show dev eth1 scope link -tentative 2>/dev/null || true)" == *"inet6 fe80:"* ]]
}

has_pd_v6() {
  [[ -n "$(ip -6 addr show dev eth0.2 scope global 2>/dev/null | awk '/inet6 / && $2 !~ /^fd0d:5283:9200:/ { print $2 }')" ]]
}

is_master_active() {
  has_wan_v4 || return 1
  has_wan_ll || return 1
  for svc in "${WAN_SERVICES[@]}"; do
    systemctl is-active --quiet "${svc}" || return 1
  done
  return 0
}

write_if_changed() {
  local path="$1"
  local content="$2"
  mkdir -p "$(dirname "${path}")"
  if [[ -f "${path}" ]] && [[ "$(cat "${path}")" == "${content}" ]]; then
    return 1
  fi
  printf '%s\n' "${content}" >"${path}"
  return 0
}

fix_avahi_runtime_perms() {
  if [[ -d /run/avahi-daemon ]]; then
    chmod 0755 /run/avahi-daemon
  fi
  if [[ -f /run/avahi-daemon/avahi-daemon.conf ]]; then
    chmod 0644 /run/avahi-daemon/avahi-daemon.conf
  fi
  if [[ -d /run/systemd/system/avahi-daemon.service.d ]]; then
    chmod 0755 /run/systemd/system/avahi-daemon.service.d
  fi
  if [[ -f /run/systemd/system/avahi-daemon.service.d/override.conf ]]; then
    chmod 0644 /run/systemd/system/avahi-daemon.service.d/override.conf
  fi
}

ensure_master_mdns() {
  fix_avahi_runtime_perms
  if [[ -f /run/avahi-daemon/avahi-daemon.conf ]] && ! systemctl is-active --quiet avahi-daemon.service; then
    systemctl reset-failed avahi-daemon.service avahi-daemon.socket 2>/dev/null || true
    systemctl start avahi-daemon.service || true
  fi
}

install_guards() {
  local seed_sentinel="${1:-0}"
  local dropin_changed=0
  local file_changed=0

  if [[ "${seed_sentinel}" -eq 1 ]] && has_vrrp_vip && [[ ! -f "${SENTINEL}" ]]; then
    touch "${SENTINEL}"
  fi

  local dropin_content
  dropin_content=$'[Unit]\nConditionPathExists=/run/vrrp-ha-master'
  for svc in "${GUARDED_UNITS[@]}"; do
    if write_if_changed "/etc/systemd/system/${svc}.d/99-vrrp-ha.conf" "${dropin_content}"; then
      dropin_changed=1
      file_changed=1
    fi
  done
  fix_avahi_runtime_perms

  local keepalived_dropin
  keepalived_dropin=$'[Service]\nExecStopPost=-/config/scripts/vrrp-ha-transition.sh stop'
  if write_if_changed "/etc/systemd/system/keepalived.service.d/99-vrrp-ha.conf" "${keepalived_dropin}"; then
    dropin_changed=1
    file_changed=1
  fi

  if [[ -f /etc/sysctl.d/99-vrrp-ha.conf ]]; then
    rm -f /etc/sysctl.d/99-vrrp-ha.conf
    file_changed=1
  fi
  sysctl -qw net.ipv6.conf.eth1.disable_ipv6=0 2>/dev/null || true

  local hook_path="/config/scripts/commit/post-hooks.d/99-vrrp-ha-sync"
  local script_path="/config/scripts/vrrp-ha-transition.sh"
  mkdir -p "$(dirname "${hook_path}")"
  if [[ "$(readlink "${hook_path}" 2>/dev/null || true)" != "${script_path}" ]]; then
    ln -sfn "${script_path}" "${hook_path}"
    file_changed=1
  fi

  if [[ "${dropin_changed}" -eq 1 ]]; then
    systemctl daemon-reload
  fi

  if [[ "${file_changed}" -eq 1 ]]; then
    echo "CHANGED"
  fi
}

demote_local() {
  rm -f "${SENTINEL}"
  /config/scripts/nat64-pool4-sync.sh flush || true
  systemctl stop avahi-daemon.service avahi-daemon.socket ddclient.service radvd.service dhcp6c@eth1.service dhclient@eth1.service 2>/dev/null || true
  for vif in eth0.2 eth0.4 eth0.8; do
    while IFS= read -r cidr; do
      [[ -n "${cidr}" ]] && ip -6 addr del "${cidr}" dev "${vif}" 2>/dev/null || true
    done < <(ip -6 addr show dev "${vif}" scope global 2>/dev/null | awk '/inet6 / && $2 !~ /^fd0d:5283:9200:/ { print $2 }')
  done
  ip -4 addr flush dev eth1 2>/dev/null || true
  ip -6 addr flush dev eth1 scope global 2>/dev/null || true
  ip link set dev eth1 down 2>/dev/null || true
  ip link set dev wg0 down 2>/dev/null || true
  ip link set dev wg1 down 2>/dev/null || true
}

action="${1:-}"
if [[ -z "${action}" && "${0##*/}" == "99-vrrp-ha-sync" ]]; then
  action="sync"
fi
if [[ "${EUID}" -ne 0 && "${action}" == "sync" ]]; then
  exec sudo -n /config/scripts/vrrp-ha-transition.sh sync
fi
case "${action}" in
  install-guards)
    install_guards 1
    ;;
  boot)
    exec 9>"${LOCK}"
    flock 9
    install_guards 0 >/dev/null
    if [[ ! -f "${SENTINEL}" ]] && ! has_vrrp_vip; then
      demote_local
    elif has_vrrp_vip; then
      /config/scripts/nat64-pool4-sync.sh sync
      ensure_master_mdns
    fi
    ;;
  sync)
    exec 9>"${LOCK}"
    flock 9
    if [[ ! -f "${SENTINEL}" ]] && ! has_vrrp_vip; then
      demote_local
    elif has_vrrp_vip; then
      /config/scripts/nat64-pool4-sync.sh sync
      ensure_master_mdns
    fi
    ;;
  master)
    exec 9>"${LOCK}"
    flock 9
    touch "${SENTINEL}"
    if is_master_active; then
      /config/scripts/nat64-pool4-sync.sh sync
      ensure_master_mdns
      ip link set dev wg0 up 2>/dev/null || true
      ip link set dev wg1 up 2>/dev/null || true
      exit 0
    fi
    sleep 2
    sysctl -qw net.ipv6.conf.eth1.disable_ipv6=0 2>/dev/null || true
    sysctl -qw net.ipv6.conf.eth1.accept_ra=2 2>/dev/null || true
    sysctl -qw net.ipv6.conf.eth1.autoconf=1 2>/dev/null || true
    if [[ "$(ip -6 addr show dev eth1 scope link 2>/dev/null || true)" == *"dadfailed"* ]]; then
      ip link set dev eth1 down 2>/dev/null || true
      sleep 1
    fi
    ip link set dev eth1 up
    for _ in $(seq 1 10); do
      has_wan_ll && break
      sleep 0.5
    done
    if ! has_wan_ll; then
      ip link set dev eth1 down 2>/dev/null || true
      sleep 1
      ip link set dev eth1 up
      for _ in $(seq 1 10); do
        has_wan_ll && break
        sleep 0.5
      done
    fi
    systemctl restart dhclient@eth1.service dhcp6c@eth1.service || true
    for _ in $(seq 1 16); do
      has_wan_v4 && has_pd_v6 && break
      sleep 0.5
    done
    /config/scripts/nat64-pool4-sync.sh sync
    fix_avahi_runtime_perms
    systemctl reset-failed avahi-daemon.service avahi-daemon.socket 2>/dev/null || true
    systemctl restart radvd.service ddclient.service avahi-daemon.service || true
    ip link set dev wg0 up 2>/dev/null || true
    ip link set dev wg1 up 2>/dev/null || true
    ;;
  backup|fault|stop)
    exec 9>"${LOCK}"
    flock 9
    demote_local
    ;;
  *)
    echo "Usage: $0 {install-guards|boot|sync|master|backup|fault|stop}" >&2
    exit 2
    ;;
esac
