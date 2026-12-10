#!/usr/bin/env bash
# Idempotent deployment of one profile onto the local cluster.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need helm; need yq
require_cluster
cd "${LLMOPS_ROOT}"

profile="${1:-local-full}"
[[ -f "environments/${profile}/environment.yaml" ]] || die "unknown local profile: ${profile}"
llmops="${LLMOPS_ROOT}/.venv/bin/llmops"
"${llmops}" render --profile "${profile}" --check \
  || die "generated manifests are stale; run 'make render' and commit the result"

install_releases() {
  local count i name repo chart version ns values ref
  count=$(yq '.releases | length' platform/releases.yaml)
  for ((i = 0; i < count; i++)); do
    export i
    yq -e ".releases[env(i)].profiles | contains([\"${profile}\"])" platform/releases.yaml >/dev/null 2>&1 || continue
    field() { yq -r ".releases[env(i)].$1" platform/releases.yaml; }
    name=$(field name); repo=$(field repo); chart=$(field chart)
    version=$(field version); ns=$(field namespace); values=$(field values)
    if [[ "${repo}" == oci://* ]]; then ref=("${repo}/${chart}"); else ref=("${chart}" --repo "${repo}"); fi
    local extra=()
    local override="environments/${profile}/values/${name}.yaml"
    [[ -f "${override}" ]] && extra=(--values "${override}")
    log "release ${name} ${version} -> ${ns}"
    hm upgrade --install "${name}" "${ref[@]}" --version "${version}" \
      --namespace "${ns}" --create-namespace --values "${values}" \
      ${extra[@]+"${extra[@]}"} --wait --timeout 10m >/dev/null
  done
}

prune_inference() {
  # kubectl apply does not delete: remove servers that left the profile.
  local wanted existing name
  wanted=$(yq -r 'select(.kind == "Deployment") | .metadata.name' "environments/${profile}/generated/inference.yaml")
  existing=$(kc -n llm-inference get deploy -l app.kubernetes.io/name=llama-server -o name | cut -d/ -f2)
  for name in ${existing}; do
    grep -qx "${name}" <<<"${wanted}" && continue
    log "removing ${name}: not part of ${profile}"
    kc -n llm-inference delete deploy,svc,pdb "${name}" --ignore-not-found
    # only present once KEDA has been installed
    kc -n llm-inference delete scaledobject "${name}" --ignore-not-found >/dev/null 2>&1 || true
  done
}

kc apply -f platform/security/namespaces.yaml >/dev/null
scripts/secrets.sh
install_releases

log "certificate authority"
kc apply -k platform/security/ca >/dev/null
kc -n cert-manager wait --for=condition=Ready certificate/llmops-root-ca --timeout=120s >/dev/null

log "data services"
kc apply -k platform/security/policies >/dev/null
kc apply -k platform/storage >/dev/null
kc -n platform-data wait --for=condition=Ready cluster.postgresql.cnpg.io/pg --timeout=600s >/dev/null
kc -n platform-data rollout status deploy/seaweedfs --timeout=600s >/dev/null
scripts/models.sh publish "${profile}"

log "application layer (${profile})"
kc apply --server-side --force-conflicts -k "environments/${profile}" >/dev/null
prune_inference
if [[ -f "environments/${profile}/needs-tenants" ]]; then
  kc -n llm-gateway rollout status deploy/litellm --timeout=900s >/dev/null
  log "tenants and keys"
  scripts/tenants.sh
  # the UI authenticates with its team's virtual key, which now exists
  scripts/secrets.sh
fi
for ns in llm-inference llm-gateway identity llm-apps; do
  for d in $(kc -n "${ns}" get deploy -o name); do
    kc -n "${ns}" rollout status "${d}" --timeout=900s
  done
done
kc -n envoy-gateway-system wait --for=condition=Programmed gateway/llmops --timeout=300s >/dev/null

mkdir -p .certs
kc -n cert-manager get secret llmops-root-ca -o jsonpath='{.data.ca\.crt}' | base64 -d > .certs/ca.crt
log "deployed ${profile}; API at https://api.llmops.localhost:8443/v1 (CA: .certs/ca.crt)"
