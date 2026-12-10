# shellcheck shell=bash
# Single source of truth for cluster targeting. Sourced by every script.
# The host's default kube context may point at a real cloud cluster, so this
# project only ever talks to its own repo-local kubeconfig and context.

# Resolve this file's own path in both bash (scripts) and zsh (interactive use).
if [[ -n "${ZSH_VERSION:-}" ]]; then
  eval '_llmops_self="${(%):-%x}"'
else
  _llmops_self="${BASH_SOURCE[0]}"
fi
LLMOPS_ROOT="$(cd "$(dirname "${_llmops_self}")/../.." && pwd)"
unset _llmops_self
# Fail closed: a wrong root would put kubeconfig and credentials somewhere else.
if [[ ! -f "${LLMOPS_ROOT}/scripts/lib/env.sh" ]]; then
  printf '[llmops] ERROR: cannot resolve repository root (got %s)\n' "${LLMOPS_ROOT}" >&2
  return 1 2>/dev/null || exit 1
fi
export LLMOPS_ROOT
export KUBECONFIG="${LLMOPS_ROOT}/.kube/llmops.yaml"
export LLMOPS_CLUSTER="llmops"
export LLMOPS_CONTEXT="kind-${LLMOPS_CLUSTER}"
export COLIMA_PROFILE="llmops"
export DOCKER_HOST="unix://${HOME}/.colima/${COLIMA_PROFILE}/docker.sock"
# A project-local docker config: the host's ~/.docker/config.json may reference
# credential helpers that no longer exist, and must not be modified from here.
export DOCKER_CONFIG="${LLMOPS_ROOT}/.docker"
if [[ ! -f "${DOCKER_CONFIG}/config.json" ]]; then
  mkdir -p "${DOCKER_CONFIG}"
  printf '{"cliPluginsExtraDirs":["/opt/homebrew/lib/docker/cli-plugins"]}\n' > "${DOCKER_CONFIG}/config.json"
fi
# Project-local helm state, independent of the user's repository list.
export HELM_CONFIG_HOME="${LLMOPS_ROOT}/.helm/config"
export HELM_CACHE_HOME="${LLMOPS_ROOT}/.helm/cache"
export HELM_DATA_HOME="${LLMOPS_ROOT}/.helm/data"
# Model cache and native-server runtime. Deliberately outside ~/Documents,
# ~/Desktop and ~/Downloads: macOS privacy protection blocks launchd agents there.
export LLMOPS_NATIVE_HOME="${LLMOPS_NATIVE_HOME:-${HOME}/.llmops}"
export KIND_NODE_IMAGE="kindest/node:v1.36.4@sha256:099e049362a1526b2db71494e1947aae99bd16290d7c895f2b7ea312e3cbfaed"

log()  { printf '[llmops] %s\n' "$*" >&2; }
die()  { printf '[llmops] ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "missing required tool: $1"; }

kc()   { kubectl --context "${LLMOPS_CONTEXT}" "$@"; }
hm()   { helm --kube-context "${LLMOPS_CONTEXT}" "$@"; }

require_cluster() {
  [[ -f "${KUBECONFIG}" ]] || die "no kubeconfig at ${KUBECONFIG}; run 'make bootstrap'"
  local current
  current="$(kubectl config current-context 2>/dev/null || true)"
  [[ "${current}" == "${LLMOPS_CONTEXT}" ]] \
    || die "refusing to run: context is '${current}', expected '${LLMOPS_CONTEXT}'"
}
