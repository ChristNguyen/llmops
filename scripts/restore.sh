#!/usr/bin/env bash
# Restore a backup made by backup.sh.
#   restore.sh [DIR]                  restore the databases (default: newest backup)
#   restore.sh --secrets-only [DIR]   restore .secrets, before deploying a new machine
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"

secrets_only=false
[[ "${1:-}" == "--secrets-only" ]] && { secrets_only=true; shift; }
source_dir="${1:-$(ls -d "${LLMOPS_NATIVE_HOME}"/backups/* 2>/dev/null | tail -1)}"
[[ -s "${source_dir}/secrets.tar" ]] || die "no backup at '${source_dir}'"

confirm() {
  printf '%s\nType "%s" to continue: ' "$1" "${LLMOPS_CLUSTER}"
  read -r answer
  [[ "${answer}" == "${LLMOPS_CLUSTER}" ]] || die "aborted"
}

if ${secrets_only}; then
  confirm "This overwrites ${LLMOPS_ROOT}/.secrets with the backup in ${source_dir}."
  tar -C "${LLMOPS_ROOT}" -xf "${source_dir}/secrets.tar"
  log "secrets restored; now run 'make deploy' and then 'make restore'"
  exit 0
fi

require_cluster
tar -xOf "${source_dir}/secrets.tar" .secrets/litellm-salt-key |
  cmp -s - "${LLMOPS_ROOT}/.secrets/litellm-salt-key" ||
  die "salt key differs from the backup; run restore.sh --secrets-only first"
confirm "This replaces the gateway and identity databases with ${source_dir}."

scale() { # replicas
  kc -n llm-gateway scale deploy/litellm --replicas="$1"
  if [[ -n "$(kc -n identity get deploy keycloak -o name --ignore-not-found)" ]]; then
    kc -n identity scale deploy/keycloak --replicas="$1"
  fi
}
trap 'scale 1' EXIT
scale 0
kc -n llm-gateway wait --for=delete pod -l app.kubernetes.io/name=litellm --timeout=180s

for dump in "${source_dir}"/*.dump; do
  database="$(basename "${dump}" .dump)"
  log "restoring ${database}"
  kc -n platform-data exec -i pg-1 -c postgres -- \
    pg_restore --clean --if-exists --single-transaction -d "${database}" <"${dump}"
done

trap - EXIT
scale 1
kc -n llm-gateway rollout status deploy/litellm --timeout=600s
log "restore complete"
