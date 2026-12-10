#!/usr/bin/env bash
# Create the local VM, cluster and Python environment. Idempotent.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
for tool in colima docker kind kubectl helm yq jq uv openssl curl llama-server; do need "${tool}"; done
cd "${LLMOPS_ROOT}"
profile="${1:-local-full}"

log "python environment"
uv sync --frozen --python 3.12 --extra test >/dev/null

infrastructure/local/colima.sh "${profile}"

if kind get clusters 2>/dev/null | grep -qx "${LLMOPS_CLUSTER}"; then
  log "kind cluster '${LLMOPS_CLUSTER}' exists"
  # node containers do not come back by themselves after the VM was stopped
  kind get nodes --name "${LLMOPS_CLUSTER}" | xargs docker start >/dev/null
  mkdir -p .kube
  kind export kubeconfig --name "${LLMOPS_CLUSTER}" --kubeconfig "${KUBECONFIG}" >/dev/null 2>&1
else
  log "creating kind cluster"
  mkdir -p .kube
  kind create cluster --name "${LLMOPS_CLUSTER}" --image "${KIND_NODE_IMAGE}" \
    --config infrastructure/local/kind-cluster.yaml --kubeconfig "${KUBECONFIG}" --wait 180s
fi
chmod 600 "${KUBECONFIG}"
require_cluster
kc wait --for=condition=Ready nodes --all --timeout=180s >/dev/null
log "cluster ready"
