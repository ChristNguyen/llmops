# Solution architecture: self-hosted LLM platform on a MacBook

Version 1.0, 2026-12-10. Diagrams are pages of [diagrams/llmops.drawio](diagrams/llmops.drawio),
built by `diagrams/build.py`.

Every statement carries its basis where it is not obvious:

| Label | Meaning |
|---|---|
| **Fact** | Read from vendor documentation or from this machine |
| **Measured** | Produced by running this repository; evidence linked |
| **Assumption** | Taken as given, not tested |
| **Proposal** | Recommended for production, not built or not run |

## 1. Executive summary

The repository runs a self-hosted LLM platform on one MacBook (M1 Max, 64 GiB).
Applications use one OpenAI-compatible API. Behind it are Envoy Gateway, LiteLLM,
llama.cpp pods on CPU, and two model servers on macOS that use the Apple GPU.
Tenants have keys, model allowlists, rate limits and budgets; people sign in
through Keycloak; metrics, logs, traces, dashboards and alerts are in place;
model versions are pinned, canaried and rolled back through a catalog in Git.

The goal is **architecture parity with a production GPU platform at reduced
capacity**. What is real, reduced, emulated, only configured or deferred is in
the [parity matrix](../parity-matrix.md). Nothing involving NVIDIA hardware,
vLLM, KServe or distributed inference has been executed.

## 2. Business and technical objectives

| Objective | How it is met |
|---|---|
| Develop agent, RAG and Text-to-SQL applications against a stable API | OpenAI-compatible endpoint with logical model names |
| Research serving behaviour locally | Same request through CPU pods, Metal and MLX; benchmark harness |
| Control access and cost per team | Virtual keys, teams, budgets, usage records |
| Move to GPU Kubernetes without changing applications | Aliases and API unchanged in the production profile |
| Keep data private | No external inference; prompts not recorded |

## 3. Functional requirements

| ID | Requirement | Status |
|---|---|---|
| FR1 | Chat, streaming, embeddings, rerank, JSON schema output, tool calling | Measured (`tests/integration`) |
| FR2 | API keys and OIDC sign-in | Measured |
| FR3 | Per-tenant model access, rate limits, token quotas, budgets | Measured (`tests/security`) |
| FR4 | Aliases, weighted routing, retry, timeout, fallback | Measured |
| FR5 | Model catalog with checksum, licence, approval, canary, rollback | Measured for checksum and rollout; promotion is a manual Git change |
| FR6 | Usage accounting per key and team | Measured |
| FR7 | Metrics, logs, traces, dashboards, alerts | Measured |
| FR8 | Backup and restore | See the failure recovery report |
| FR9 | GitOps delivery | Argo CD installed; sync from GitHub waits for a repository and token |

## 4. Non-functional requirements

| Quality | Local target | Production target (Proposal) |
|---|---|---|
| Availability | Survive the loss of a pod or a native process | 99.9 % for the API, multi-zone |
| Latency | Interactive use for small models | TTFT and TPOT objectives per model, agreed from GPU benchmarks |
| Security | Authenticated, isolated, private by default | Plus external secrets, mTLS, image signing, audit store |
| Operability | One command per task, idempotent | GitOps with promotion between environments |
| Portability | Configuration differs per environment, application code does not | Same |
| Recoverability | Databases and credentials restorable | Point-in-time recovery |

## 5. Constraints and assumptions

Facts about the machine: Apple M1 Max, 10 CPU cores, 32-core GPU, 64 GiB unified
memory, macOS 26. Containers in the Colima VM used here have no GPU; a krunkit VM
can expose it to pods through Vulkan, more slowly than Metal
([measurement](../research/gpu-in-pod.md)). LiteLLM's JWT
authentication and audit logs are Enterprise features and are not used.

Constraints: at most 6 vCPU and 24 GiB for the VM and about 14 GiB for native
inference; free software; no changes to the system trust store, to the default
kube context or to other Docker configuration.

Assumptions: a single operator on a trusted laptop; test credentials only;
model quality is not being evaluated.

## 6. Technology research

One component per responsibility, with versions and release links, is in the
[technology matrix](../research/technology-matrix.md).

## 7. Architecture decision records

[ADR 0001-0010](../adr/): VM runtime; kind and kindnet; Envoy and LiteLLM
responsibilities; no KServe locally; SeaweedFS; CloudNativePG and Valkey; native
inference networking; model selection; catalog renderer; prompt privacy.

## 8. System context

![System context](diagrams/context.png)

## 9. Container architecture

![Overview](diagrams/overview.png)

| Container | Responsibility | State |
|---|---|---|
| Envoy Gateway | TLS, JWT routes, body and rate limits, request id, access log | none |
| LiteLLM | Keys, teams, quotas, aliases, routing, fallback, spend | PostgreSQL, Valkey |
| llama.cpp pods | CPU inference, one deployment per model version | model files fetched at start |
| Native servers | Metal and MLX inference on macOS | host model cache |
| Keycloak | Users, clients, tokens; realm imported from Git | PostgreSQL |
| Open WebUI | Chat UI using the `demo` tenant key (GPU chat models) | own volume |
| PostgreSQL, Valkey, SeaweedFS | State | persistent volumes |
| Prometheus, Loki, Tempo, OTel Collector, Grafana | Telemetry | persistent volumes |
| KEDA, Argo CD, cert-manager | Scaling, delivery, certificates | cluster objects |

## 10. Component architecture

![Components](diagrams/components.png)

Custom code is small: `src/llmops` (catalog validation, rendering, model fetch,
native process management, tenant reconcile, CRD schema export), shell scripts
for operations, and the test suites. There are no custom services or operators.
Business rules are pure functions (`render.py`, `catalog.py`) tested without a
cluster.

## 11. Deployment architecture

![Deployment](diagrams/deployment.png)

Profiles: `local-minimal` (gateway, three small models, metrics) and
`local-full` (everything). `production-gpu` is configuration only. Only
`127.0.0.1:8443` is published.

## 12. Inference request sequence

![Sequence](diagrams/sequence.png)
![Request lifecycle](diagrams/request-lifecycle.png)

Timeouts: 60 s to the next streamed chunk, 120 s per model call, 300 s at the
gateway route. Two retries; a deployment that fails repeatedly cools down for
20 s; then the alias fallback chain applies.

## 13. Model deployment lifecycle

![Model lifecycle](diagrams/model-lifecycle.png)

The catalog pins repository, revision, size and SHA-256. The file is verified at
download and again by the pod before the server starts. Rollouts use
`maxUnavailable: 0`, so a bad version does not take capacity away. Rollback is a
Git revert, render and deploy.

## 14. Security architecture

![Authorization and trust boundaries](diagrams/authorization.png)

Layers: TLS with a private CA; virtual key (plus a validated JWT on `/sso/v1`);
admin routes need a `platform-admin` token and the master key; per-team model
allowlists and limits; default-deny NetworkPolicy, with egress to the macOS host
only from the gateway; restricted pod security where images allow; prompts not
recorded. Details: [threat model](../security/threat-model.md) and
[assessment](../security/assessment.md), which lists open image vulnerabilities.

## 15. Observability architecture

![Observability](diagrams/observability.png)

Three dashboards (platform overview, inference backends, gateway), eight alert
rules, JSON access logs with request id, traces that join Envoy and LiteLLM.
Alertmanager has no external receiver configured.

## 16. Reliability and failure handling

Measured behaviour per injected fault is in the
[failure recovery report](../runbooks/failure-recovery-report.md). All Kubernetes
nodes share one VM, so the results describe pod and process recovery only.

Single points of failure locally: the laptop, the VM, Envoy (one replica),
LiteLLM (one replica), PostgreSQL, Valkey, SeaweedFS, Keycloak, and each native
server. The production profile removes the gateway, database and cache ones
(Proposal).

## 17. Capacity planning

Measured consumption is in the [resource report](../benchmarks/resource-report.md).

Locally, concurrency is bounded by llama.cpp slots (2 per CPU pod, 4 on Metal)
and by the CPU limit of 2 per pod. Requests beyond the slots wait in the server
queue; KEDA adds a `chat-small` replica when that queue grows.

For GPUs (Proposal), size from measurements on the target hardware: pick the
model and context length, find the highest request rate that still meets TTFT
and TPOT objectives per replica, then add replicas for peak load plus one
failure. MacBook figures must not be used for this.

## 18. Performance benchmark results

Full tables and raw samples are in [benchmarks](../benchmarks/). Summary and
interpretation are in the [benchmark report](../benchmarks/report.md).

## 19. Production parity

See the [parity matrix](../parity-matrix.md).

## 20. Production migration plan

![Production target](diagrams/production-gpu.png)

See the [migration guide](../production-migration/guide.md) for the component
mapping, order of work and GPU validation procedure.

## 21. Operational runbooks

[Operations runbook](../runbooks/operations.md): lifecycle, tenants and keys,
releases and rollback, backup and restore, alerts, request tracing,
troubleshooting.

## 22. Known limitations

The full list is in [limitations](../limitations.md).

- One laptop and one VM: no node, zone or hardware fault tolerance.
- In-cluster inference is CPU-only; accelerated servers run outside Kubernetes
  and are not scheduled, scaled or health-managed by it (launchd restarts them).
- llama.cpp slots are not vLLM continuous batching; no PagedAttention, KV cache
  tiering or distributed inference.
- `mlx_lm.server` has no authentication.
- `chat-default` v2 is a configuration revision of the same weights.
- Metrics from the MLX server are not scraped; it exposes none.
- Controller namespaces are not default-deny; they only block the macOS host.
- Argo CD reads the repository with automated sync off, and has no SSO.
- Models are small; answers are not a quality statement.
- Open image vulnerabilities, mainly in Open WebUI (see the assessment).

## 23. Cost and resource considerations

Software cost is zero; the licences that restrict use are in
[licensing](../security/licensing.md). The local cost is memory, disk and
battery (see the resource report). The token prices in the catalog are internal
chargeback units used to exercise budgets, not money.

Production cost (Proposal) is dominated by GPUs: the number of replicas per
model times GPUs per replica, plus spare capacity for rollouts and failure.
Estimate it only after the GPU benchmarks in the migration guide.

## 24. References

- LiteLLM Enterprise features: <https://docs.litellm.ai/docs/enterprise>
- Envoy Gateway: <https://gateway.envoyproxy.io/docs/>
- Gateway API: <https://gateway-api.sigs.k8s.io/>
- KServe LLMInferenceService: <https://kserve.github.io/website/>
- llm-d: <https://llm-d.ai/>
- vLLM: <https://docs.vllm.ai/>
- llama.cpp server: <https://github.com/ggml-org/llama.cpp/tree/master/tools/server>
- mlx-lm: <https://github.com/ml-explore/mlx-lm>
- NVIDIA GPU Operator: <https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/>
- CloudNativePG: <https://cloudnative-pg.io/documentation/>
- Keycloak: <https://www.keycloak.org/documentation>
- KEDA: <https://keda.sh/docs/>
- Release pages for pinned versions: [technology matrix](../research/technology-matrix.md)
