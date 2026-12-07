#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "${SCRIPT_DIR}/../.." && pwd)
BUILD_DIR="${SCRIPT_DIR}/build"
SECRETS_FILE="${REPO_ROOT}/proxmox/secrets/hosts.sops.yaml"
SSH_PUBKEY_FILE="${HOME}/.ssh/id_rsa.pub"
IMAGE_TAG="pve-autoinstaller:trixie"

BASE_ISO_NAME="proxmox-ve_9.3-1.iso"
BASE_ISO_URL="https://enterprise.proxmox.com/iso/${BASE_ISO_NAME}"
BASE_ISO_SHA256="cc4fc97b9ac3a5712ad5b665195753571923a18e11f5c2ebb113fdc29a50bd36"

NVME_ISO_NAME="pve-9.3-auto-nvme.iso"
SATA_ISO_NAME="pve-9.3-auto-sata.iso"

TMP_DIR=""
cleanup() {
  if [[ -n "${TMP_DIR}" && -d "${TMP_DIR}" ]]; then
    rm -rf "${TMP_DIR}"
  fi
}
trap cleanup EXIT

usage() {
  cat <<'EOF'
Usage: build.sh <command>

Commands:
  validate             Build tooling container and validate Ventoy JSON, first-boot.sh, and answer.toml profiles.
  build                Validate, download/verify base ISO, and build NVMe + SATA unattended ISOs (default).
  copy <ventoy-dir>    Copy all 3 ISOs and ventoy/ventoy.json onto a mounted Ventoy partition.
EOF
}

detect_container_cli() {
  if command -v podman >/dev/null 2>&1; then
    printf 'podman\n'
  elif command -v docker >/dev/null 2>&1; then
    printf 'docker\n'
  else
    printf 'Error: neither podman nor docker is installed.\n' >&2
    exit 1
  fi
}

sha256_file() {
  local file_path="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "${file_path}" | awk '{print $1}'
  else
    shasum -a 256 "${file_path}" | awk '{print $1}'
  fi
}

verify_iso_sha256() {
  local file_path="$1"
  local expected="$2"
  local actual
  actual=$(sha256_file "${file_path}")
  if [[ "${actual}" != "${expected}" ]]; then
    printf 'Error: SHA256 mismatch for %s (got %s, expected %s)\n' "${file_path}" "${actual}" "${expected}" >&2
    return 1
  fi
}

ensure_build_image() {
  local cli="$1"
  "${cli}" build \
    --pull=missing \
    -t "${IMAGE_TAG}" \
    -f "${SCRIPT_DIR}/Containerfile" \
    "${SCRIPT_DIR}"
}

render_templates() {
  mkdir -p "${BUILD_DIR}"
  TMP_DIR=$(mktemp -d "${BUILD_DIR}/.tmp-XXXXXX")
  chmod 0700 "${TMP_DIR}"

  if [[ ! -f "${SECRETS_FILE}" ]]; then
    printf 'Error: secrets file not found at %s\n' "${SECRETS_FILE}" >&2
    exit 1
  fi
  if [[ ! -f "${SSH_PUBKEY_FILE}" ]]; then
    printf 'Error: SSH public key not found at %s\n' "${SSH_PUBKEY_FILE}" >&2
    exit 1
  fi

  local root_hash ssh_pubkey
  root_hash=$(sops -d --extract '["root_password_hash"]' "${SECRETS_FILE}")
  ssh_pubkey=$(< "${SSH_PUBKEY_FILE}")

  ROOT_HASH="${root_hash}" \
  SSH_PUBKEY="${ssh_pubkey}" \
  ANSWER_TMPL="${SCRIPT_DIR}/templates/answer.toml.tmpl" \
  FIRST_BOOT_TMPL="${SCRIPT_DIR}/templates/first-boot.sh.tmpl" \
  OUT_DIR="${TMP_DIR}" \
  python3 - <<'PY'
import os
import pathlib

root_hash = os.environ["ROOT_HASH"].strip()
ssh_pubkey = os.environ["SSH_PUBKEY"].strip()
out_dir = pathlib.Path(os.environ["OUT_DIR"])
answer_tmpl = pathlib.Path(os.environ["ANSWER_TMPL"]).read_text(encoding="utf-8")
first_boot_tmpl = pathlib.Path(os.environ["FIRST_BOOT_TMPL"]).read_text(encoding="utf-8")

for name, val in (("root_password_hash", root_hash), ("ssh_pubkey", ssh_pubkey)):
    if not val:
        raise SystemExit(f"Empty {name}")
    if any(ch in val for ch in ('"', "\\", "\n", "\r", "'")):
        raise SystemExit(f"Unsupported quote/backslash/newline character in {name}")

for profile, (fkey, fval) in {
    "nvme": ("ID_PATH", "*-nvme-*"),
    "sata": ("ID_BUS", "ata"),
}.items():
    rendered = (
        answer_tmpl
        .replace("__ROOT_PASSWORD_HASH__", root_hash)
        .replace("__ROOT_SSH_PUBLIC_KEY__", ssh_pubkey)
        .replace("__DISK_FILTER_KEY__", fkey)
        .replace("__DISK_FILTER_VALUE__", fval)
    )
    out_answer = out_dir / f"answer-{profile}.toml"
    out_answer.write_text(rendered, encoding="utf-8")
    os.chmod(out_answer, 0o600)

first_boot = first_boot_tmpl.replace("__OPERATOR_SSH_PUBLIC_KEY__", ssh_pubkey)
out_first_boot = out_dir / "first-boot.sh"
out_first_boot.write_text(first_boot, encoding="utf-8")
os.chmod(out_first_boot, 0o755)
PY

  unset root_hash ssh_pubkey
}

run_validate() {
  local cli
  cli=$(detect_container_cli)

  python3 -m json.tool "${SCRIPT_DIR}/ventoy/ventoy.json" >/dev/null
  render_templates
  bash -n "${TMP_DIR}/first-boot.sh"

  ensure_build_image "${cli}"

  "${cli}" run --rm \
    -v "${TMP_DIR}:/work:ro" \
    "${IMAGE_TAG}" \
    bash -euo pipefail -c '
      proxmox-auto-install-assistant --version
      proxmox-auto-install-assistant validate-answer /work/answer-nvme.toml
      proxmox-auto-install-assistant validate-answer /work/answer-sata.toml
    '
}

ensure_base_iso() {
  local iso_path="${BUILD_DIR}/${BASE_ISO_NAME}"
  mkdir -p "${BUILD_DIR}"

  if [[ -f "${iso_path}" ]]; then
    if verify_iso_sha256 "${iso_path}" "${BASE_ISO_SHA256}" 2>/dev/null; then
      printf 'Cached %s verified (SHA256 OK).\n' "${BASE_ISO_NAME}"
      return 0
    fi
    printf 'Cached %s failed checksum; re-downloading...\n' "${BASE_ISO_NAME}"
    rm -f "${iso_path}"
  fi

  printf 'Downloading %s...\n' "${BASE_ISO_URL}"
  curl -fL --retry 3 -C - -o "${iso_path}.part" "${BASE_ISO_URL}"
  verify_iso_sha256 "${iso_path}.part" "${BASE_ISO_SHA256}"
  mv "${iso_path}.part" "${iso_path}"
  printf 'Downloaded and verified %s.\n' "${BASE_ISO_NAME}"
}

prepare_variant_iso() {
  local cli="$1"
  local answer_name="$2"
  local output_name="$3"

  printf 'Building %s...\n' "${output_name}"
  rm -f "${BUILD_DIR}/${output_name}"

  "${cli}" run --rm \
    -v "${BUILD_DIR}:/build" \
    -v "${TMP_DIR}:/work:ro" \
    "${IMAGE_TAG}" \
    bash -euo pipefail -c '
      proxmox-auto-install-assistant prepare-iso "/build/$1" \
        --fetch-from iso \
        --answer-file "/work/$2" \
        --on-first-boot /work/first-boot.sh \
        --output "/build/$3"
      ls_root=$(xorriso -indev "/build/$3" -ls / 2>/dev/null || true)
      printf "%s\n" "${ls_root}"
      for required in auto-installer-mode.toml answer.toml proxmox-first-boot; do
        if ! grep -q "${required}" <<<"${ls_root}"; then
          printf "Error: expected %s in root of %s\n" "${required}" "$3" >&2
          exit 1
        fi
      done
    ' -- "${BASE_ISO_NAME}" "${answer_name}" "${output_name}"
}

run_build() {
  local cli
  cli=$(detect_container_cli)

  run_validate
  ensure_base_iso
  prepare_variant_iso "${cli}" "answer-nvme.toml" "${NVME_ISO_NAME}"
  prepare_variant_iso "${cli}" "answer-sata.toml" "${SATA_ISO_NAME}"

  printf 'Build complete:\n'
  ls -lh "${BUILD_DIR}/${BASE_ISO_NAME}" "${BUILD_DIR}/${NVME_ISO_NAME}" "${BUILD_DIR}/${SATA_ISO_NAME}"
}

run_copy() {
  local target="${1:-}"
  if [[ -z "${target}" || ! -d "${target}" ]]; then
    printf 'Error: provide a valid mounted Ventoy directory (got "%s").\n' "${target}" >&2
    usage >&2
    exit 1
  fi

  local iso
  for iso in "${BASE_ISO_NAME}" "${NVME_ISO_NAME}" "${SATA_ISO_NAME}"; do
    if [[ ! -f "${BUILD_DIR}/${iso}" ]]; then
      printf 'Error: missing %s/%s; run build first.\n' "${BUILD_DIR}" "${iso}" >&2
      exit 1
    fi
  done

  mkdir -p "${target}/ventoy"
  cp -f "${SCRIPT_DIR}/ventoy/ventoy.json" "${target}/ventoy/ventoy.json"
  cp -f "${BUILD_DIR}/${BASE_ISO_NAME}" "${target}/${BASE_ISO_NAME}"
  cp -f "${BUILD_DIR}/${NVME_ISO_NAME}" "${target}/${NVME_ISO_NAME}"
  cp -f "${BUILD_DIR}/${SATA_ISO_NAME}" "${target}/${SATA_ISO_NAME}"
  sync

  printf 'Copied ISOs and Ventoy config to %s:\n' "${target}"
  ls -lh "${target}/${BASE_ISO_NAME}" "${target}/${NVME_ISO_NAME}" "${target}/${SATA_ISO_NAME}" "${target}/ventoy/ventoy.json"
}

main() {
  local cmd="${1:-build}"
  case "${cmd}" in
    validate)
      run_validate
      ;;
    build)
      run_build
      ;;
    copy)
      shift || true
      run_copy "${1:-}"
      ;;
    -h|--help|help)
      usage
      ;;
    *)
      printf 'Unknown command: %s\n' "${cmd}" >&2
      usage >&2
      exit 1
      ;;
  esac
}

main "$@"
