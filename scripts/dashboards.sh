#!/usr/bin/env bash
# Confirm the dashboards are loaded and say where to open them.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster

port=18402
kubectl --context "${LLMOPS_CONTEXT}" -n observability \
  port-forward svc/kps-grafana "${port}:80" >/dev/null &
forward=$!
trap 'kill "${forward}" 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do
  curl -s -o /dev/null "http://127.0.0.1:${port}/api/health" && break
  sleep 1
done

# credentials go through a config file on stdin, not the process arguments
grafana() {
  printf 'user = "admin:%s"\n' "$(cat "${LLMOPS_ROOT}/.secrets/grafana-admin-password")" |
    curl -sf -K - "http://127.0.0.1:${port}$1"
}
for file in "${LLMOPS_ROOT}"/platform/observability/monitoring/dashboards/*.json; do
  uid="$(jq -r .uid "${file}")"
  url="$(grafana "/api/dashboards/uid/${uid}" | jq -r .meta.url)" ||
    die "dashboard '${uid}' is not loaded in Grafana"
  printf '  %-24s https://grafana.llmops.localhost:8443%s\n' "$(jq -r .title "${file}")" "${url}"
done
log "user admin, password in .secrets/grafana-admin-password (CA: .certs/ca.crt)"
