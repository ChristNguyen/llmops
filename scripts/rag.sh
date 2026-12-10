#!/usr/bin/env bash
# Index the documentation into pgvector, or ask a question answered from it.
#   rag.sh index
#   rag.sh ask "how do I roll back a model?"
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster

export LLMOPS_PG_PORT=18406
kubectl --context "${LLMOPS_CONTEXT}" -n platform-data \
  port-forward --address 127.0.0.1 svc/pg-rw "${LLMOPS_PG_PORT}:5432" >/dev/null 2>&1 &
forward=$!
trap 'kill "${forward}" 2>/dev/null || true' EXIT
for _ in $(seq 1 50); do
  (exec 3<>"/dev/tcp/127.0.0.1/${LLMOPS_PG_PORT}") 2>/dev/null && break
  sleep 0.2
done
# the password reaches the driver through the environment, not the arguments
PGPASSWORD="$(< "${LLMOPS_ROOT}/.secrets/pg-rag-password")" \
  "${LLMOPS_ROOT}/.venv/bin/llmops" rag "$@"
