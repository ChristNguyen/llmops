#!/usr/bin/env bash
# Generate some GPU traffic, then screenshot every web UI into docs/screenshots.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
need node
need curl

export LITELLM_PORT=18403 PROMETHEUS_PORT=18404 ALERTMANAGER_PORT=18405

forwards=()
close_forwards() { kill "${forwards[@]}" 2>/dev/null || true; }
trap close_forwards EXIT

forward() { # namespace service local-port remote-port
  kubectl --context "${LLMOPS_CONTEXT}" -n "$1" port-forward --address 127.0.0.1 \
    "svc/$2" "$3:$4" >/dev/null &
  forwards+=("$!")
  curl -s -o /dev/null --retry 20 --retry-connrefused --retry-delay 1 "http://127.0.0.1:$3/" ||
    die "no answer from $2 through the tunnel"
}

# The key travels through a header file, never through the process arguments.
chat() { # model
  curl -sf -o /dev/null --max-time 120 --cacert "${LLMOPS_ROOT}/.certs/ca.crt" \
    -H @<(printf 'Authorization: Bearer %s' "$(< "${LLMOPS_ROOT}/.secrets/key-open-webui")") \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"$1\",\"max_tokens\":160,\"stream\":true,\"messages\":[{\"role\":\"user\",\"content\":\"List five uses of a GPU.\"}]}" \
    https://api.llmops.localhost:8443/v1/chat/completions
}

forward llm-gateway litellm "${LITELLM_PORT}" 4000
forward observability kps-prometheus "${PROMETHEUS_PORT}" 9090
forward observability kps-alertmanager "${ALERTMANAGER_PORT}" 9093

log "sending requests to the GPU models so the dashboards have data"
for _ in $(seq 1 8); do
  chat chat-pro || die "chat-pro did not answer; is 'make native-up' running?"
  chat chat-default-metal || die "chat-default-metal did not answer"
  sleep 10
done

node "${LLMOPS_ROOT}/scripts/screenshots.mjs" "$@"
