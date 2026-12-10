#!/usr/bin/env bash
# Back up the state that cannot be rebuilt from Git: the gateway and identity
# databases, and the credentials that go with them (the salt key decrypts DB
# columns). Models are re-publishable from the local cache; metrics, logs and
# traces are not backed up.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
require_cluster

umask 077
target="${LLMOPS_NATIVE_HOME}/backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "${target}"

for database in litellm keycloak; do
  [[ "$(kc -n platform-data exec pg-1 -c postgres -- \
    psql -tAc "select 1 from pg_database where datname='${database}'")" == "1" ]] || continue
  kc -n platform-data exec pg-1 -c postgres -- pg_dump -Fc -d "${database}" \
    >"${target}/${database}.dump"
  [[ -s "${target}/${database}.dump" ]] || die "empty dump for ${database}"
done
tar -C "${LLMOPS_ROOT}" -cf "${target}/secrets.tar" .secrets
log "backup written to ${target}"
