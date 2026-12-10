#!/usr/bin/env bash
# Apply platform/identity/tenants.yaml to the gateway.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
port=18400
kubectl --context "${LLMOPS_CONTEXT}" -n llm-gateway \
  port-forward svc/litellm "${port}:4000" >/dev/null &
forward=$!
trap 'kill "${forward}" 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:${port}/health/liveliness" && break
  sleep 1
done
LITELLM_MASTER_KEY="$(cat "${LLMOPS_ROOT}/.secrets/litellm-master-key")" \
  "${LLMOPS_ROOT}/.venv/bin/llmops" tenants --endpoint "http://127.0.0.1:${port}"
