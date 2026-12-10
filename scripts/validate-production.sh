#!/usr/bin/env bash
# Static validation of the production-gpu profile. Nothing is applied anywhere:
# this proves the manifests are well formed, not that they work on GPUs.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need kubeconform
need helm
need kubectl

kserve_version=v0.21.0
gpu_operator_version=v26.7.3
profile="${LLMOPS_ROOT}/environments/production-gpu"
work="${LLMOPS_ROOT}/.cache/validate"
mkdir -p "${work}/schemas"

crd="${work}/llminferenceservices-${kserve_version}.yaml"
[[ -s "${crd}" ]] || curl -fsSL -o "${crd}" \
  "https://raw.githubusercontent.com/kserve/kserve/${kserve_version}/config/crd/full/llmisvc/serving.kserve.io_llminferenceservices.yaml"
"${LLMOPS_ROOT}/.venv/bin/llmops" crd-schema --crd "${crd}" --version v1alpha2 \
  --output "${work}/schemas/llminferenceservice_v1alpha2.json"

# no -ignore-missing-schemas: an unvalidated kind must fail the run
validate() {
  kubeconform -strict -summary \
    -schema-location default \
    -schema-location "${work}/schemas/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json" \
    -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' \
    "$@"
}

log "kustomize build + schema validation"
kubectl kustomize "${profile}" >"${work}/production.yaml"
validate "${work}/production.yaml"
log "multi-node example (not part of the kustomization)"
validate "${profile}/inference/distributed-example.yaml"

log "helm templates with production values"
hm template gpu-operator gpu-operator --repo https://helm.ngc.nvidia.com/nvidia \
  --version "${gpu_operator_version}" -n gpu-operator \
  -f "${profile}/values/gpu-operator.yaml" >"${work}/gpu-operator.yaml"
validate -skip CustomResourceDefinition "${work}/gpu-operator.yaml"
hm template valkey valkey --repo https://valkey.io/valkey-helm --version 1.1.1 -n platform-data \
  -f "${LLMOPS_ROOT}/platform/storage/valkey/values.yaml" \
  -f "${profile}/values/valkey.yaml" >"${work}/valkey.yaml"
validate "${work}/valkey.yaml"
hm template kps kube-prometheus-stack \
  --repo https://prometheus-community.github.io/helm-charts --version 94.7.1 -n observability \
  -f "${LLMOPS_ROOT}/platform/observability/prometheus-stack.values.yaml" \
  -f "${profile}/values/kps.yaml" >"${work}/kps.yaml"
validate -skip CustomResourceDefinition "${work}/kps.yaml"
log "production-gpu is schema-valid (CONFIGURED; never executed)"
