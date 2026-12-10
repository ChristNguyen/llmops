#!/usr/bin/env bash
# Start (or verify) the dedicated Colima VM for a profile.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/lib/env.sh"

profile="${1:-local-full}"
case "${profile}" in
  local-minimal) cpu=4; memory=10 ;;
  local-full)    cpu=6; memory=24 ;;
  *) die "unknown profile: ${profile}" ;;
esac

if colima status --profile "${COLIMA_PROFILE}" >/dev/null 2>&1; then
  log "colima profile '${COLIMA_PROFILE}' already running"
  exit 0
fi

# COLIMA_DISK_IMAGE lets an operator supply a pre-downloaded, checksum-verified
# VM image when the built-in download stalls (it has no resume timeout).
image_args=()
if [[ -n "${COLIMA_DISK_IMAGE:-}" ]]; then
  [[ -f "${COLIMA_DISK_IMAGE}" ]] || die "disk image not found: ${COLIMA_DISK_IMAGE}"
  image_args=(--disk-image "${COLIMA_DISK_IMAGE}")
fi

# --activate=false keeps the user's current docker context untouched.
colima start --profile "${COLIMA_PROFILE}" \
  --vm-type vz --mount-type virtiofs \
  --cpu "${cpu}" --memory "${memory}" --disk 120 \
  --activate=false \
  "${image_args[@]+"${image_args[@]}"}"

# multi-node kind exhausts the default inotify limits
colima ssh --profile "${COLIMA_PROFILE}" -- sudo sysctl -w \
  fs.inotify.max_user_watches=1048576 fs.inotify.max_user_instances=8192 >/dev/null
