#!/usr/bin/env bash
# Point Argo CD at the private Git repository named in .env.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
cd "${LLMOPS_ROOT}"
profile="${1:-local-full}"

[[ -f .env ]] || die ".env missing: copy .env.example and set the repository URL and token"
url=$(sed -n 's/^GITOPS_REPO_URL=//p' .env)
token=$(sed -n 's/^GITOPS_REPO_TOKEN=//p' .env)
[[ "${url}" == https://* && "${url}" != *"<"* ]] || die "set GITOPS_REPO_URL in .env"
[[ -n "${token}" ]] || die "set GITOPS_REPO_TOKEN in .env"

{
  printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: gitops-repo\n  namespace: argocd\n'
  printf '  labels: {argocd.argoproj.io/secret-type: repository}\n'
  printf "stringData:\n  type: git\n  url: '%s'\n  username: git\n  password: '%s'\n" "${url}" "${token}"
} | kc apply -f - >/dev/null
kc apply -f platform/gitops/project.yaml >/dev/null
sed "s|__REPO_URL__|${url}|g" "gitops/${profile}.yaml" | kc apply -f - >/dev/null
log "Argo CD applications created; watch: kubectl -n argocd get applications"
