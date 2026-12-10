#!/usr/bin/env bash
# Point Argo CD at the private Git repository named in .env.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster
need yq
cd "${LLMOPS_ROOT}"
profile="${1:-local-full}"

[[ -f .env ]] || die ".env missing: copy .env.example and set the repository URL and token"
setting() { sed -n "s/^$1=//p" .env; }
url=$(setting GITOPS_REPO_URL)
key_file=$(setting GITOPS_SSH_KEY_FILE)
token=$(setting GITOPS_REPO_TOKEN)
[[ -n "${url}" && "${url}" != *"<"* ]] || die "set GITOPS_REPO_URL in .env"

# The credential reaches kubectl on stdin, never as a process argument.
repository_secret() {
  printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: gitops-repo\n  namespace: argocd\n'
  printf '  labels: {argocd.argoproj.io/secret-type: repository}\n'
  printf "stringData:\n  type: git\n  url: '%s'\n" "${url}"
  if [[ -n "${key_file}" ]]; then
    printf '  sshPrivateKey: |\n'
    sed 's/^/    /' "${key_file}"
  else
    printf "  username: git\n  password: '%s'\n" "${token}"
  fi
}

if [[ -n "${key_file}" ]]; then
  [[ "${url}" == git@* || "${url}" == ssh://* ]] || die "a deploy key needs an SSH repository URL"
  [[ -r "${key_file}" ]] || die "cannot read ${key_file}"
else
  [[ "${url}" == https://* && -n "${token}" ]] \
    || die "set GITOPS_SSH_KEY_FILE, or an https URL with GITOPS_REPO_TOKEN"
fi
repository_secret | kc apply -f - >/dev/null
kc apply -f platform/gitops/project.yaml >/dev/null
# GITOPS_SYNC=manual creates the applications without automated sync, so their
# difference from the cluster can be read before Argo CD may change or prune.
filter='.'
[[ "${GITOPS_SYNC:-auto}" == manual ]] && filter='del(.spec.syncPolicy.automated)'
sed "s|__REPO_URL__|${url}|g" "gitops/${profile}.yaml" | yq "${filter}" | kc apply -f - >/dev/null
log "Argo CD applications created (sync: ${GITOPS_SYNC:-auto}); watch: kc -n argocd get applications"
