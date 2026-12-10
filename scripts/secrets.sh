#!/usr/bin/env bash
# Generate local test credentials once and project them into the cluster.
# Values live only in .secrets/ (gitignored, mode 0600) and in Kubernetes
# Secrets; they are fed to kubectl on stdin, never as process arguments.
# Production replaces this with an external secret manager.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need openssl

dir="${LLMOPS_ROOT}/.secrets"
umask 077
mkdir -p "${dir}"

gen() { # name prefix
  [[ -s "${dir}/$1" ]] || printf '%s%s' "${2:-}" "$(openssl rand -hex 24)" > "${dir}/$1"
}
gen inference-api-key
gen litellm-master-key sk-
gen litellm-salt-key sk-
gen pg-litellm-password
gen valkey-password
gen s3-admin-access-key
gen s3-admin-secret-key
gen s3-reader-access-key
gen s3-reader-secret-key

[[ "${1:-}" == "--generate-only" ]] && exit 0
require_cluster

val() { cat "${dir}/$1"; }
apply_secret() { # namespace name type key=value...
  local ns="$1" name="$2" type="$3"
  shift 3
  {
    printf 'apiVersion: v1\nkind: Secret\nmetadata: {name: %s, namespace: %s}\ntype: %s\nstringData:\n' \
      "${name}" "${ns}" "${type}"
    local pair
    for pair in "$@"; do
      printf "  %s: '%s'\n" "${pair%%=*}" "${pair#*=}"
    done
  } | kc apply -f - >/dev/null
}

apply_secret llm-inference inference-api-key Opaque "key=$(val inference-api-key)"
apply_secret llm-inference model-store-reader Opaque \
  "access-key=$(val s3-reader-access-key)" "secret-key=$(val s3-reader-secret-key)"

apply_secret llm-gateway inference-api-key Opaque "key=$(val inference-api-key)"
apply_secret llm-gateway litellm-secrets Opaque \
  "master-key=$(val litellm-master-key)" "salt-key=$(val litellm-salt-key)" \
  "redis-password=$(val valkey-password)" \
  "database-url=postgresql://litellm:$(val pg-litellm-password)@pg-rw.platform-data.svc.cluster.local:5432/litellm"

apply_secret platform-data pg-litellm kubernetes.io/basic-auth \
  "username=litellm" "password=$(val pg-litellm-password)"
apply_secret platform-data valkey-users Opaque "default=$(val valkey-password)"

s3_config=$(cat <<JSON
{"identities":[
 {"name":"platform-admin","credentials":[{"accessKey":"$(val s3-admin-access-key)","secretKey":"$(val s3-admin-secret-key)"}],
  "actions":["Admin","Read","Write","List","Tagging"]},
 {"name":"model-reader","credentials":[{"accessKey":"$(val s3-reader-access-key)","secretKey":"$(val s3-reader-secret-key)"}],
  "actions":["Read:models","List:models"]}
]}
JSON
)
apply_secret platform-data seaweedfs-s3-config Opaque "s3.json=$(tr -d '\n' <<<"${s3_config}")"
log "secrets applied"
