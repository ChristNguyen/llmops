# Benchmark report

Measured on 2026-12-10 on one MacBook (M1 Max), **on battery power**.
Full table: [results-20261210-210506.md](results-20261210-210506.md); raw samples
are in the JSON file of the same name. Reproduce with `make benchmark`.

## What was compared

| Target | Engine | Hardware | Model | Slots |
|---|---|---|---|---|
| `cpu` | llama.cpp in a Kubernetes pod | 2 vCPU | Qwen3.5 2B Q4_K_M | 2 |
| `metal` | llama.cpp on macOS | Apple GPU | the same file | 4 |
| `mlx` | mlx_lm on macOS | Apple GPU | Qwen3.5 9B 4-bit | batched |

Every request went through the gateway (Envoy, TLS, LiteLLM) with streaming.
`mlx` runs a larger model, so do not compare its speed with the other two.
Percentiles come from 8 to 24 requests each; treat p95 and p99 as the worst
observed value, not as a stable estimate.

## Headline numbers

| Scenario (concurrency) | cpu | metal | mlx |
|---|---|---|---|
| Time to first token, single chat (1), p50 | 0.40 s | 0.07 s | 0.23 s |
| Output tokens/s, single chat (1) | 25 | 121 | 42 |
| Output tokens/s, chat (4) | 26 | 248 | 93 |
| Time to first token, long input (1), p50 | 25.4 s | 1.17 s | 6.59 s |
| Time to first token, burst of 24, p50 | 27.2 s | 2.46 s | 7.85 s |
| Requests within target, burst of 24 | 2 | 20 | 8 |

"Within target" means first token within 5 s and the whole answer within 60 s.

## What the numbers show

- **Same model, GPU against CPU:** about 5 times the output rate for one chat and
  about 22 times faster to the first token on a long prompt.
- **CPU concurrency is queueing, not scaling.** Output stays near 26 tokens/s from
  1 to 8 concurrent requests, while time to first token grows from 0.4 s to 30 s.
  The pod has 2 slots and 2 CPUs.
- **GPU batching helps up to the slot count.** Metal rises from 121 to 248
  tokens/s between 1 and 4 concurrent requests. At 8 the throughput is flat and
  requests wait about 2 s.
- **MLX degrades at 8 concurrent requests:** throughput falls from 93 to 79
  tokens/s and time to first token reaches 6.7 s. Four concurrent requests is the
  practical limit for the 9B model here.
- **Long prompts cost memory on MLX:** the server's footprint grew from about 6 GiB
  to 13 GiB with four long inputs at once.

## Errors

One request in the whole run failed: `cpu`, long input, concurrency 4, HTTP 408.
The p95 for that scenario is about 105 s, and the gateway gives a model call 120 s.
CPU pods are not usable for long prompts under concurrency.

## The first run and the defect it found

[The first run](before-cache-limit-20261210-202636.md) had errors in five CPU
scenarios, up to 8 of 8 requests. The `chat-default` pod was being killed for
running out of memory: llama.cpp's prompt cache defaults to 8 GiB and the pod
limit was 3.5 GiB. Cache size and checkpoint count are now set from the model
catalog, a unit test checks that they fit the memory limit, and an alert fires on
container restarts. The second run had no restarts.

## What these numbers do not tell you

They are not capacity estimates for NVIDIA GPUs or for vLLM. Batching, memory
bandwidth and kernels differ. Size production from measurements on the target
hardware, as described in the [migration guide](../production-migration/guide.md).
Platform services share the VM's CPUs with the CPU pods, and battery power may
lower the GPU clock; neither effect was measured.
