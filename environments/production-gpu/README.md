# production-gpu profile

**Status: CONFIGURED. Never executed.** These manifests have been validated for
schema correctness only (`make validate-production`). No GPU, vLLM, KServe,
llm-d, distributed inference or throughput behaviour has been tested.

Same API and logical aliases as the local profiles. What changes is below the
gateway: KServe `LLMInferenceService` (vLLM, llm-d scheduler) replaces llama.cpp
Deployments and the macOS-native servers.

Prerequisites on the target cluster: NVIDIA GPU Operator, KServe LLMInferenceService
controller v0.21 with its llm-d dependencies, Envoy Gateway, cert-manager, CNPG,
KEDA, a Prometheus Operator and an enterprise S3 store. See
`docs/production-migration/guide.md` for the order and the GPU validation steps.

Replace every `REPLACE_*` value before applying.
