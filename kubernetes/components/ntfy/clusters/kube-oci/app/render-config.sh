#!/bin/sh
set -eu
umask 077

hash_pw() {
  printf '%s\n%s\n' "$1" "$1" | ntfy user hash 2>/dev/null | tr -d '\r\n'
}

rand_pw() {
  od -An -tx1 -N 24 /dev/urandom | tr -d ' \n'
}

ADMIN_PW=$(cat /run/secrets/ntfy-auth/admin_password)
ADMIN_TOKEN=$(cat /run/secrets/ntfy-auth/admin_token)
PUB_PLATFORM_TOKEN=$(cat /run/secrets/ntfy-auth/platform_publisher_token)
PUB_INTERNAL_TOKEN=$(cat /run/secrets/ntfy-auth/internal_publisher_token)
SUB_MOBILE_TOKEN=$(cat /run/secrets/ntfy-auth/mobile_subscriber_token)

ADMIN_HASH=$(hash_pw "$ADMIN_PW")
# Ephemeral random password hashes disable password logins for non-interactive accounts (token-only).
PUB_PLATFORM_HASH=$(hash_pw "$(rand_pw)")
PUB_INTERNAL_HASH=$(hash_pw "$(rand_pw)")
SUB_MOBILE_HASH=$(hash_pw "$(rand_pw)")

cat > /run/ntfy/server.yml <<EOF
base-url: "https://ntfy.apps.jackie.gg"
listen-http: ":8080"
metrics-listen-http: ":9090"
behind-proxy: true
# Structured JSON lets vlagent index fields directly; overrides keep routine traffic at INFO
# while capturing login attempts (/v1/account/token) and auth rate-limit strikes (42909).
log-format: "json"
log-level: "info"
log-level-overrides:
  - "http_path=/v1/account/token -> debug"
  - "error_code=42909 -> debug"
upstream-base-url: "https://ntfy.sh"
auth-file: "/var/lib/ntfy/user.db"
auth-default-access: "deny-all"
cache-file: "/var/lib/ntfy/cache.db"
cache-duration: "72h"
template-dir: "/etc/ntfy/templates"
enable-signup: false
enable-login: true
require-login: true
auth-users:
  - "admin:${ADMIN_HASH}:admin"
  - "publisher-platform:${PUB_PLATFORM_HASH}:user"
  - "publisher-internal:${PUB_INTERNAL_HASH}:user"
  - "subscriber-mobile:${SUB_MOBILE_HASH}:user"
auth-access:
  - "publisher-platform:homelab-*:write-only"
  - "publisher-internal:homelab-*:write-only"
  - "subscriber-mobile:homelab-*:read-only"
auth-tokens:
  - "admin:${ADMIN_TOKEN}:admin"
  - "publisher-platform:${PUB_PLATFORM_TOKEN}:kube-platform"
  - "publisher-internal:${PUB_INTERNAL_TOKEN}:kube-internal"
  - "subscriber-mobile:${SUB_MOBILE_TOKEN}:mobile"
EOF
