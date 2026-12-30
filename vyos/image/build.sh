#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT_DIR="${OUT_DIR:-${SCRIPT_DIR}/build}"
VYOS_BUILD_REPO="${VYOS_BUILD_REPO:-https://github.com/vyos/vyos-build.git}"
VYOS_BUILD_REF="${VYOS_BUILD_REF:-rolling}"
BUILDER_IMAGE="${BUILDER_IMAGE:-docker.io/vyos/vyos-build:rolling}"
BUILD_BY="${BUILD_BY:-homelab@internal.jackie.gg}"

WORK_DIR=""
cleanup() {
  if [[ -n "${WORK_DIR}" && -d "${WORK_DIR}" ]]; then
    rm -rf "${WORK_DIR}"
  fi
}
trap cleanup EXIT

detect_container_cli() {
  if command -v docker >/dev/null 2>&1; then
    printf 'docker\n'
  elif command -v podman >/dev/null 2>&1; then
    printf 'podman\n'
  else
    printf 'Error: neither docker nor podman is installed.\n' >&2
    exit 1
  fi
}

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  printf 'Error: %s must run on an x86_64 Linux host (detected %s %s).\n' "$0" "$(uname -s)" "$(uname -m)" >&2
  exit 1
fi

CONTAINER_CLI=$(detect_container_cli)
WORK_DIR=$(mktemp -d "${TMPDIR:-/tmp}/vyos-build-XXXXXX")
chmod 0755 "${WORK_DIR}"

printf 'Cloning vyos-build (%s)...\n' "${VYOS_BUILD_REF}"
git clone --depth 1 --branch "${VYOS_BUILD_REF}" "${VYOS_BUILD_REPO}" "${WORK_DIR}/vyos-build"

printf 'Pulling %s...\n' "${BUILDER_IMAGE}"
"${CONTAINER_CLI}" pull "${BUILDER_IMAGE}"

printf 'Building VyOS Rolling cloud-init QCOW2 image...\n'
"${CONTAINER_CLI}" run --rm --privileged \
  -v "${WORK_DIR}/vyos-build:/vyos" \
  -v "${SCRIPT_DIR}:/flavors:ro" \
  -e VYOS_BUILD_FLAVORS_DIR=/flavors \
  -w /vyos \
  "${BUILDER_IMAGE}" \
  ./build-vyos-image cloud-init \
    --architecture amd64 \
    --build-by "${BUILD_BY}"

shopt -s nullglob
qcow2_files=("${WORK_DIR}"/vyos-build/build/vyos-*-cloud-init-amd64.qcow2)
shopt -u nullglob

if [[ "${#qcow2_files[@]}" -ne 1 ]]; then
  printf 'Error: expected 1 built QCOW2 artifact, found %d.\n' "${#qcow2_files[@]}" >&2
  exit 1
fi

src_qcow2="${qcow2_files[0]}"
artifact_name=$(basename "${src_qcow2}")
mkdir -p "${OUT_DIR}"
dst_qcow2="${OUT_DIR}/${artifact_name}"

cp "${src_qcow2}" "${dst_qcow2}"
(
  cd "${OUT_DIR}"
  sha256sum "${artifact_name}" > "${artifact_name}.sha256"
)

printf 'Built image: %s\n' "${dst_qcow2}"
