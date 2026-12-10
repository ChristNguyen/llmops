#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
colima list 2>/dev/null | awk -v p="${COLIMA_PROFILE}" 'NR==1 || $1==p'
require_cluster
echo; kc get nodes
echo; kc get pods -A -o wide | grep -E 'NAMESPACE|llm-|platform-data|envoy|identity|observability|argocd' | awk '{print $1, $2, $3, $4, $5, $8}' | column -t
echo; kc get gateway,httproute -A
echo; echo "native servers:"; "${LLMOPS_ROOT}/scripts/native.sh" status
