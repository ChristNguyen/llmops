# Parity matrix: this MacBook against a production GPU platform

Labels:

- **REAL**: runs here and was exercised; the same mechanism is used in production.
- **REDUCED**: runs here with less capacity or redundancy.
- **EMULATED**: a stand-in with different technology behind the same interface.
- **CONFIGURED**: manifests exist and pass schema checks; never executed.
- **DEFERRED**: not built.

Everything runs on one Apple M1 Max laptop. Nothing here is a statement about
NVIDIA performance or about surviving a machine failure.

## Compute and serving

| Capability | Label | Evidence or gap |
|---|---|---|
| OpenAI-compatible API, streaming, tools, JSON | REAL | `tests/integration` |
| CPU inference in pods | REAL | llama.cpp, `make benchmark` |
| GPU inference | EMULATED | Apple Metal and MLX as macOS processes, not pods |
| GPU inside a pod | EMULATED | One measurement over Vulkan, [research](research/gpu-in-pod.md); not part of the platform |
| `nvidia.com/gpu`, GPU Operator, DCGM | CONFIGURED | `environments/production-gpu` |
| vLLM on KServe | CONFIGURED | `environments/production-gpu` |
| Continuous batching | REDUCED | llama.cpp slots, not vLLM scheduling |
| GPU partitioning (MIG, HAMi) | DEFERRED | |
| KV-cache tiering | DEFERRED | Needs NVIDIA GPUs |
| Topology-aware scheduling, RDMA, multi-node inference | DEFERRED | |
| Speculative decoding | DEFERRED | One trial with a 0.8B draft was slower, [details](limitations.md); not enabled |
| Routing by KV or prefix cache | CONFIGURED | llm-d scheduler in `environments/production-gpu`; locally weights only |
| Prefill/decode disaggregation (separate pools) | DEFERRED | Not configured in any profile |

## Gateway, access and cost

| Capability | Label | Evidence or gap |
|---|---|---|
| TLS ingress with private CA | REAL | `tests/integration` |
| SSO (Keycloak), tenants, model access policy | REAL | `tests/security`, `tests/integration/test_sso.py` |
| Rate limits and budgets per team | REAL | `tests/security` |
| Prompt and response bodies not stored or logged | REAL | canary tests over logs, traces and database |
| Input guardrail (injection, personal data) | REDUCED | Pattern rules, input only; tried on the running gateway. No safety model, no output check |
| Routing, canary weights | REAL | `tests/integration` |
| Fallback | REAL | Measured: MLX stopped, requests served by Metal, none failed |
| Cost per million tokens | REDUCED | `make cost`: measured throughput, hourly price supplied by the reader |
| High availability | REDUCED | Two gateway replicas on two kind nodes; database, cache and storage single |

## Model lifecycle

| Capability | Label | Evidence or gap |
|---|---|---|
| Model catalog with licence, revision and checksum | REAL | `models/catalog/catalog.yaml`, unit tests |
| Release gate before changing a model | REAL | `make eval`; run on `chat-pro` and `chat-default-metal`. Not enforced by CI, which has no GPU |
| Versioned prompts | REDUCED | Files in Git, pinned by the suite; no prompt registry service |
| User feedback | REDUCED | Thumbs in the chat UI, counted by `make feedback` |
| Retrieval (RAG) | REDUCED | pgvector, embeddings and rerank through the gateway; indexes `docs/` only |
| Fine-tuning | DEFERRED | `make finetune` exists; the one run was stopped for lack of memory and has no result |
| Promotion and rollback through the catalog | CONFIGURED | Test written, not run |

## Operations

| Capability | Label | Evidence or gap |
|---|---|---|
| Metrics, logs, dashboards | REAL | [demo guide](demo.md) |
| Traces | REDUCED | Gateway and ingress traces arrive in Tempo; not reviewed end to end |
| Alerts | REDUCED | While the Metal server was suspended `NativeBackendDown` and `ModelFallbackActive` fired, then `GatewayLatencyHighP95`. `GatewayErrorRateHigh` fired once on an admin route, a false positive since filtered out |
| GPU utilisation and memory | EMULATED | `ioreg` exporter instead of DCGM |
| Autoscaling on queue and latency | REDUCED | KEDA on `chat-small` only; scale-out under load not measured |
| CI | REAL | GitHub Actions: tests, lint, manifests, secret scan |
| GitOps delivery | CONFIGURED | Argo CD reads the repository and shows differences; automated sync is off, [why](progress.md) |
| Failure recovery | REDUCED | 4 of 13 scenarios, [report](runbooks/failure-recovery-report.md) |
| Backup | REAL | `make backup`; chat UI data and the vector index are not included |
| Restore | CONFIGURED | Script written, never run |
| Namespace quotas | DEFERRED | No `ResourceQuota` or `LimitRange` |
| Service level objectives and soak tests | DEFERRED | None defined |
| Supply chain | REDUCED | Pinned versions and secret scan in CI; no image scan, SBOM or signing in CI |
| Node, zone or hardware failure | DEFERRED | One laptop |
