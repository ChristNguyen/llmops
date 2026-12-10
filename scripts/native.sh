#!/usr/bin/env bash
# Manage the Metal-accelerated inference servers that run directly on macOS.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need uv

action="${1:?usage: native.sh <up|down|status> [profile]}"
profile="${2:-local-full}"
venv="${LLMOPS_NATIVE_HOME}/venv"

case "${action}" in
  up)
    "${LLMOPS_ROOT}/scripts/secrets.sh" --generate-only
    if [[ ! -x "${venv}/bin/mlx_lm.server" ]]; then
      log "creating native runtime environment in ${venv}"
      uv venv --python 3.12 "${venv}" >/dev/null
      # exact versions from the project lock file
      (cd "${LLMOPS_ROOT}" && uv export --frozen --extra native --no-emit-project --no-hashes) \
        | VIRTUAL_ENV="${venv}" uv pip install --quiet --requirement /dev/stdin
    fi
    "${LLMOPS_ROOT}/.venv/bin/llmops" native --profile "${profile}" up
    ;;
  down) "${LLMOPS_ROOT}/.venv/bin/llmops" native --profile "${profile}" down ;;
  status)
    launchctl list | awk 'NR==1 || /io\.llmops\./'
    ;;
  *) die "unknown action: ${action}" ;;
esac
