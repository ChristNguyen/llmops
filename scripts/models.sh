#!/usr/bin/env bash
# Model artifact workflow: download (pinned + verified) and publish to the
# in-cluster object store.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"

action="${1:?usage: models.sh <download|publish|list> [profile]}"
profile="${2:-local-full}"
llmops="${LLMOPS_ROOT}/.venv/bin/llmops"
[[ -x "${llmops}" ]] || die "python environment missing; run 'make bootstrap'"

case "${action}" in
  download) "${llmops}" download --profile "${profile}" ;;
  list)     "${llmops}" models --profile "${profile}" ;;
  publish)
    require_cluster
    port=18333
    # kubectl directly, not the kc function: $! must be kubectl itself so the
    # trap does not leave a forward behind.
    kubectl --context "${LLMOPS_CONTEXT}" -n platform-data \
      port-forward svc/seaweedfs-s3 "${port}:8333" >/dev/null &
    forward=$!
    trap 'kill "${forward}" 2>/dev/null || true' EXIT
    for _ in $(seq 1 30); do
      curl -s -o /dev/null "http://127.0.0.1:${port}" && break
      sleep 1
    done
    LLMOPS_S3_ACCESS_KEY="$(cat "${LLMOPS_ROOT}/.secrets/s3-admin-access-key")" \
    LLMOPS_S3_SECRET_KEY="$(cat "${LLMOPS_ROOT}/.secrets/s3-admin-secret-key")" \
      "${llmops}" publish --profile "${profile}" --endpoint "http://127.0.0.1:${port}"
    ;;
  *) die "unknown action: ${action}" ;;
esac
