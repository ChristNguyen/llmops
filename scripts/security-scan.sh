#!/usr/bin/env bash
# Supply-chain and configuration checks: secrets, IaC, image CVEs and SBOMs.
# Writes docs/security/scan-report.md. Findings are reported, not hidden; only a
# leaked secret fails the run.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
need trivy
need gitleaks
need jq

cd "${LLMOPS_ROOT}"
report="docs/security/scan-report.md"
work=".cache/scan"
sbom="${LLMOPS_NATIVE_HOME}/sbom"
mkdir -p "${work}" "${sbom}" "$(dirname "${report}")"

log "secrets in git history"
gitleaks git --no-banner --redact . 

log "manifest misconfigurations"
rm -rf "${work}/rendered" && mkdir -p "${work}/rendered"
for profile in local-full production-gpu; do
  kubectl kustomize "environments/${profile}" >"${work}/rendered/${profile}.yaml"
done
trivy config --quiet --severity HIGH,CRITICAL --format json "${work}/rendered" >"${work}/config.json"

{
  printf '# Security scan report\n\nGenerated %s by `make security-test`.\n\n' "$(date +%F)"
  printf '## Secrets\n\ngitleaks over the git history: no leaks.\n\n'
  printf '## Manifest misconfigurations (HIGH, CRITICAL)\n\n'
  printf '| profile | id | severity | resource | finding |\n|---|---|---|---|---|\n'
  jq -r '.Results[]? | .Target as $t | .Misconfigurations[]? |
    "| \($t) | \(.ID) | \(.Severity) | \(.CauseMetadata.Resource // "-") | \(.Title) |"' \
    "${work}/config.json" | sort -u
  printf '\n## Image vulnerabilities (linux/arm64)\n\n'
  printf '| image | critical | high | fixable critical+high |\n|---|---|---|---|\n'
} >"${report}"

log "image vulnerabilities and SBOMs"
images="$(kc get pods -A -o json | jq -r '.items[]
  | select(.metadata.namespace != "kube-system" and .metadata.namespace != "local-path-storage")
  | (.spec.containers + (.spec.initContainers // []))[].image' | sort -u)"
for image in ${images}; do
  name="$(printf '%s' "${image%@*}" | tr '/:' '__')"
  if ! trivy image --quiet --image-src remote --platform linux/arm64 --scanners vuln \
    --severity HIGH,CRITICAL --timeout 20m --format json "${image}" >"${work}/${name}.json"; then
    printf '| %s | scan failed | | |\n' "${image%@*}" >>"${report}"
    continue
  fi
  jq -r --arg image "${image%@*}" '[.Results[]?.Vulnerabilities[]?] as $v |
    "| \($image) | \([$v[] | select(.Severity=="CRITICAL")] | length) | " +
    "\([$v[] | select(.Severity=="HIGH")] | length) | " +
    "\([$v[] | select(.FixedVersion != null and .FixedVersion != "")] | length) |"' \
    "${work}/${name}.json" >>"${report}"
  trivy image --quiet --image-src remote --platform linux/arm64 --timeout 20m \
    --format cyclonedx --output "${sbom}/${name}.cdx.json" "${image}"
done
printf '\nSBOMs (CycloneDX) are written to `~/.llmops/sbom/`.\n' >>"${report}"
log "report written to ${report}"
