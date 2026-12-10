#!/usr/bin/env bash
# Delete the llmops cluster and VM. Other clusters and profiles are untouched.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
printf 'This deletes the %s kind cluster, its VM and all data in it.\nType "%s" to continue: ' \
  "${LLMOPS_CLUSTER}" "${LLMOPS_CLUSTER}"
read -r answer
[[ "${answer}" == "${LLMOPS_CLUSTER}" ]] || die "aborted"
"${LLMOPS_ROOT}/scripts/native.sh" down
kind delete cluster --name "${LLMOPS_CLUSTER}" --kubeconfig "${KUBECONFIG}" || true
colima delete --profile "${COLIMA_PROFILE}" --force
log "model cache kept at ${LLMOPS_NATIVE_HOME} (remove manually to reclaim disk)"
