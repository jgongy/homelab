#!/bin/sh
set -eu

if [ -n "${CERTMATE_DRY_RUN:-}" ]; then
  echo "dry run, skipping caddy deploy"
  exit 0
fi

if [ "${CERTMATE_DOMAIN:-}" != "certmate.internal.jackie.gg" ]; then
  echo "unexpected CERTMATE_DOMAIN: ${CERTMATE_DOMAIN:-<unset>}" >&2
  exit 1
fi

if [ -z "${CERTMATE_FULLCHAIN_PATH:-}" ] || [ -z "${CERTMATE_KEY_PATH:-}" ]; then
  echo "missing CERTMATE_FULLCHAIN_PATH or CERTMATE_KEY_PATH" >&2
  exit 1
fi

tls_dir="/var/lib/certmate/caddy-tls"
tmp_cert="${tls_dir}/.fullchain.pem.tmp.$$"
tmp_key="${tls_dir}/.privkey.pem.tmp.$$"
trap 'rm -f "$tmp_cert" "$tmp_key"' EXIT

install -m 0644 "$CERTMATE_FULLCHAIN_PATH" "$tmp_cert"
install -m 0640 "$CERTMATE_KEY_PATH" "$tmp_key"
mv -f "$tmp_cert" "${tls_dir}/fullchain.pem"
mv -f "$tmp_key" "${tls_dir}/privkey.pem"
trap - EXIT

curl -fsS -X POST \
  -H "Content-Type: text/caddyfile" \
  -H "Cache-Control: must-revalidate" \
  --data-binary @/etc/caddy/Caddyfile \
  http://127.0.0.1:2019/load
