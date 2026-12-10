#!/usr/bin/env bash
# Replace the gateway master key and every tenant key. Old keys stop working.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster

secrets="${LLMOPS_ROOT}/.secrets"
port=18401
kubectl --context "${LLMOPS_CONTEXT}" -n llm-gateway \
  port-forward svc/litellm "${port}:4000" >/dev/null &
forward=$!
trap 'kill "${forward}" 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:${port}/health/liveliness" && break
  sleep 1
done

aliases="$(cd "${secrets}" && ls key-* | sed 's/^key-//')"
payload="$(printf '%s\n' ${aliases} | jq -R . | jq -sc '{key_aliases: .}')"
# the header is read from stdin so that the key never appears in the process list
printf 'Authorization: Bearer %s' "$(cat "${secrets}/litellm-master-key")" |
  curl -sf -o /dev/null -H @- -H 'Content-Type: application/json' \
    -d "${payload}" "http://127.0.0.1:${port}/key/delete"
kill "${forward}"

rm "${secrets}"/key-* "${secrets}/litellm-master-key"
"${LLMOPS_ROOT}/scripts/secrets.sh"
kc -n llm-gateway rollout restart deploy/litellm
kc -n llm-gateway rollout status deploy/litellm --timeout=600s
"${LLMOPS_ROOT}/scripts/tenants.sh"
"${LLMOPS_ROOT}/scripts/secrets.sh"
if [[ -n "$(kc -n llm-apps get deploy open-webui -o name --ignore-not-found)" ]]; then
  kc -n llm-apps rollout restart deploy/open-webui
fi
log "keys rotated; update any client that held an old key"
