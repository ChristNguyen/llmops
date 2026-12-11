#!/usr/bin/env bash
# Unit test the SLO alert rules with promtool. The Prometheus image has no shell,
# so promtool runs as a short-lived pod from the image the cluster already has.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
cd "${LLMOPS_ROOT}"

namespace=observability
name=llmops-alert-test
image="$(kc -n "${namespace}" get statefulset prometheus-kps-prometheus \
  -o jsonpath='{.spec.template.spec.containers[0].image}')"
work="$(mktemp -d)"
cleanup() {
  rm -rf "${work}"
  kc -n "${namespace}" delete pod,configmap "${name}" --ignore-not-found >/dev/null
}
trap cleanup EXIT

yq '.spec' platform/observability/slo/slo.yaml >"${work}/rules.yaml"
cp tests/observability/slo-rules.test.yaml "${work}/test.yaml"
kc -n "${namespace}" delete pod,configmap "${name}" --ignore-not-found >/dev/null
kc -n "${namespace}" create configmap "${name}" \
  --from-file="${work}/rules.yaml" --from-file="${work}/test.yaml" >/dev/null
kc -n "${namespace}" apply -f - >/dev/null <<POD
apiVersion: v1
kind: Pod
metadata: {name: ${name}}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65534, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: promtool
      image: ${image}
      command: [/bin/promtool, test, rules, /rules/test.yaml]
      env: [{name: TMPDIR, value: /scratch}]
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: {drop: [ALL]}
      resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {memory: 256Mi}}
      volumeMounts: [{name: rules, mountPath: /rules}, {name: scratch, mountPath: /scratch}]
  volumes:
    - {name: rules, configMap: {name: ${name}}}
    - {name: scratch, emptyDir: {}}
POD

phase=""
for _ in $(seq 60); do
  phase="$(kc -n "${namespace}" get pod "${name}" -o jsonpath='{.status.phase}')"
  [[ "${phase}" == Succeeded || "${phase}" == Failed ]] && break
  sleep 2
done
kc -n "${namespace}" logs "${name}" || true
[[ "${phase}" == Succeeded ]] || die "alert rule tests did not pass (pod ${phase:-missing})"
