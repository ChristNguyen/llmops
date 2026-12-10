#!/usr/bin/env bash
# LoRA fine-tune of the MLX model on the Apple GPU, gated by held-out questions.
# The adapter is accepted only if it passes the suite; the base model is scored
# on the same questions for comparison.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib/env.sh"
need curl

model="${LLMOPS_NATIVE_HOME}/models/qwen3.5-9b-mlx-4bit"
model="$(dirname "$(find "${model}" -name config.json | head -1)")"
work="${LLMOPS_NATIVE_HOME}/finetune/platform-v1"
bin="${LLMOPS_NATIVE_HOME}/venv/bin"
llmops="${LLMOPS_ROOT}/.venv/bin/llmops"
port=18407
export HF_HUB_OFFLINE=1
[[ -x "${bin}/mlx_lm.lora" && -f "${model}/config.json" ]] || die "run 'make native-up' first"

"${llmops}" finetune-data --output "${work}/data"
log "training the adapter on the GPU"
"${bin}/mlx_lm.lora" --model "${model}" --train --data "${work}/data" \
  --adapter-path "${work}/adapter" --iters "${ITERS:-200}" --batch-size 2 --num-layers 8 \
  --learning-rate 1e-4

server=""
stop_server() { [[ -z "${server}" ]] || { kill "${server}" 2>/dev/null; wait "${server}" 2>/dev/null; } || true; server=""; }
trap stop_server EXIT
score() { # label extra-server-arguments...
  local label="$1"; shift
  "${bin}/mlx_lm.server" --model "${model}" --host 127.0.0.1 --port "${port}" \
    --chat-template-args '{"enable_thinking": false}' "$@" >"${work}/server-${label}.log" 2>&1 &
  server=$!
  curl -sf -o /dev/null --retry 90 --retry-connrefused --retry-delay 2 \
    "http://127.0.0.1:${port}/health" || die "the ${label} server did not start"
  local verdict=0
  LLMOPS_API_KEY=unused "${llmops}" eval --model default_model \
    --suite "${LLMOPS_ROOT}/evals/platform-facts.yaml" --base-url "http://127.0.0.1:${port}" \
    --output "${LLMOPS_ROOT}/docs/benchmarks/finetune-${label}.json" || verdict=$?
  stop_server
  return "${verdict}"
}
log "scoring the base model"
score base || true
log "scoring the fine-tuned adapter"
score adapter --adapter-path "${work}/adapter" || die "the adapter did not pass the gate"
log "adapter accepted: ${work}/adapter"
