#!/usr/bin/env bash
# The same API with curl. Run from the repository root.
set -euo pipefail
key="$(cat .secrets/key-research-agents)"
api=https://api.llmops.localhost:8443/v1

# the key is passed as a header from stdin so that it never shows in `ps`
call() {
  printf 'Authorization: Bearer %s' "${key}" |
    curl -sS --fail-with-body --cacert .certs/ca.crt -H @- -H 'Content-Type: application/json' "$@"
}

call "${api}/models" | jq -r '.data[].id'
call "${api}/chat/completions" -d '{"model":"chat-default",
  "messages":[{"role":"user","content":"Say hello in one sentence."}],"max_tokens":40}' |
  jq -r '.choices[0].message.content'
