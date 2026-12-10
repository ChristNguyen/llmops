#!/usr/bin/env bash
# Show the resource budget of a profile and what a deploy would change.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
cd "${LLMOPS_ROOT}"
profile="${1:-local-full}"
.venv/bin/llmops render --profile "${profile}" --check

echo "In-cluster inference (per pod x replicas):"
yq -r 'select(.kind=="Deployment") | .spec.template.spec.containers[0].resources as $r
  | "  " + .metadata.name + " x" + (.spec.replicas|tostring)
  + "  requests cpu=" + $r.requests.cpu + " mem=" + $r.requests.memory
  + "  limits cpu=" + $r.limits.cpu + " mem=" + $r.limits.memory' \
  "environments/${profile}/generated/inference.yaml" | grep -v '^---'

echo "Native (macOS) models, weights on disk:"
.venv/bin/llmops models --profile "${profile}" \
  | jq -r '.[] | select(.runtime != "llamacpp-cpu") | "  \(.deployment) \(.artifact)"'

if (require_cluster) >/dev/null 2>&1; then
  echo "Changes against the running cluster:"
  kc diff -k "environments/${profile}" 2>/dev/null | grep -E '^diff ' | awk '{print "  " $NF}' \
    || echo "  none"
fi
