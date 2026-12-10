#!/usr/bin/env bash
# Read-only environment and health checks. Exits non-zero on any failure.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
cd "${LLMOPS_ROOT}" || exit 1
profile="${1:-local-full}"
failures=0
ok()   { printf '  ok    %s\n' "$*"; }
bad()  { printf '  FAIL  %s\n' "$*"; failures=$((failures + 1)); }
warn() { printf '  warn  %s\n' "$*"; }

echo "tools"
for tool in colima docker kind kubectl helm yq jq uv openssl curl llama-server; do
  command -v "${tool}" >/dev/null 2>&1 && ok "${tool}" || bad "${tool} not installed"
done

echo "host resources"
free_disk=$(df -g "${HOME}" | awk 'NR==2 {print $4}')
[[ "${free_disk}" -ge 50 ]] && ok "${free_disk} GiB free disk" || bad "only ${free_disk} GiB free disk (need 50)"
free_pct=$(memory_pressure -Q 2>/dev/null | awk -F': ' '/free percentage/ {gsub("%","",$2); print $2}')
[[ "${free_pct:-0}" -ge 15 ]] && ok "${free_pct}% memory free" || warn "only ${free_pct:-?}% memory free"

echo "virtual machine"
need_cpu=6; need_mem=24
[[ "${profile}" == "local-minimal" ]] && { need_cpu=4; need_mem=10; }
if read -r cpus memory < <(colima list --json 2>/dev/null \
    | jq -r "select(.name==\"${COLIMA_PROFILE}\" and .status==\"Running\") | \"\(.cpus) \(.memory/1073741824|floor)\""); then
  [[ "${cpus}" -ge "${need_cpu}" && "${memory}" -ge "${need_mem}" ]] \
    && ok "VM ${cpus} CPU / ${memory} GiB" \
    || bad "VM ${cpus} CPU / ${memory} GiB is below ${profile} (${need_cpu}/${need_mem}); recreate with 'make stop' and bootstrap"
  host_ip=$(colima ssh --profile "${COLIMA_PROFILE}" -- getent ahostsv4 host.lima.internal | awk 'NR==1{print $1}')
  want_ip=$(yq -r .nativeHostIP "environments/${profile}/environment.yaml")
  [[ "${host_ip}" == "${want_ip}" ]] && ok "host gateway ${host_ip}" || bad "host gateway ${host_ip} != configured ${want_ip}"
else
  bad "colima profile '${COLIMA_PROFILE}' is not running"
fi

echo "cluster isolation"
if (require_cluster) >/dev/null 2>&1; then
  ok "context ${LLMOPS_CONTEXT} from ${KUBECONFIG#"${LLMOPS_ROOT}/"}"
  not_ready=$(kc get nodes --no-headers 2>/dev/null | grep -vc ' Ready ')
  [[ "${not_ready}" == "0" ]] && ok "all nodes ready" || bad "${not_ready} node(s) not ready"
else
  bad "project kubeconfig missing or wrong context"
fi

echo "configuration"
if [[ -x .venv/bin/llmops ]]; then
  .venv/bin/llmops render --profile "${profile}" --check >/dev/null 2>&1 \
    && ok "catalog valid, manifests current" || bad "catalog invalid or manifests stale ('make render')"
else
  bad "python environment missing ('make bootstrap')"
fi

echo "ports"
for port in 8443 18081 18082; do
  owner=$(lsof -nP -iTCP:"${port}" -sTCP:LISTEN 2>/dev/null | awk 'NR==2{print $1}')
  case "${owner}" in
    "") ok "${port} free" ;;
    ssh|limactl|colima|llama-ser*|python*) ok "${port} used by the platform (${owner})" ;;
    *) bad "${port} used by ${owner}" ;;
  esac
done

echo
[[ "${failures}" -eq 0 ]] && echo "doctor: all checks passed" || echo "doctor: ${failures} check(s) failed"
exit "$((failures > 0))"
