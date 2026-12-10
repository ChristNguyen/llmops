# Migration to NVIDIA GPU Kubernetes

The `environments/production-gpu` profile is schema-validated only
(`make validate-production`). Everything below that touches a GPU is a procedure
to execute, not a result.

## What stays and what changes
| Concern | Local | Production |
|---|---|---|
| Client API, aliases, auth model | unchanged | unchanged (a unit test keeps the alias sets equal) |
| Model server | llama.cpp pods, native Metal/MLX | vLLM through KServe `LLMInferenceService` |
| Routing to replicas | Kubernetes Service | llm-d scheduler and InferencePool |
| Autoscaling signal | `llamacpp:requests_deferred` | `vllm:num_requests_waiting` |
| Ingress | NodePort on loopback, private CA | LoadBalancer, enterprise CA or ACME, 3 Envoy replicas |
| Gateway | 1 LiteLLM | 3 replicas across zones, PDB |
| PostgreSQL / Valkey | 1 instance each | 3 PostgreSQL with WAL archiving, Valkey replicas |
| Model store | SeaweedFS | enterprise S3 with versioning and encryption |
| Secrets | generated files | external secret manager with rotation |
| Policies | NetworkPolicy by kindnet | the production CNI; re-run the isolation tests |

## Order of work
1. Cluster with a GPU node pool, CNI with NetworkPolicy, storage classes, DNS, certificates.
2. NVIDIA GPU Operator with `values/gpu-operator.yaml`. Check `nvidia.com/gpu` is allocatable and DCGM metrics are scraped.
3. KServe 0.21 LLMInferenceService controller with its dependencies (Gateway API Inference Extension, LeaderWorkerSet for multi-node).
4. Platform services (Envoy Gateway, cert-manager, CNPG with the Barman Cloud plugin, Valkey, KEDA, observability), then Argo CD.
5. Publish models to S3. Add checksums and licence records to the catalog for the production artifacts; they differ from the local GGUF files.
6. Replace every `REPLACE_*` value, then apply the profile through Argo CD.
7. Run the integration and security suites against the new endpoint.

## GPU validation procedure (all still open)
| Capability | How to validate | Pass condition |
|---|---|---|
| GPU scheduling | `nvidia-smi` in a model pod; node labels and taints | Pods only on GPU nodes, requested count visible |
| vLLM serving | Integration suite per alias | All tests pass; tool and JSON parsers match each model |
| Prefix caching | vLLM prefix-cache hit metrics under a shared system prompt | Hits above zero, TTFT drops |
| Continuous batching | Concurrency sweep with `tests/performance` | Throughput rises with concurrency until the KV cache saturates |
| Tensor parallelism | `chat-pro` on 2 GPUs | Both GPUs busy; no OOM at the context limit |
| Data / expert / prefill-decode parallelism | `inference/distributed-example.yaml` on RDMA nodes, NCCL tests first | NCCL bandwidth as expected, then serving tests |
| llm-d routing | Replica distribution and cache-aware scoring | Requests with a shared prefix reach the same replica |
| Autoscaling | Load until the waiting queue exceeds the threshold | Replicas follow; scale-in does not cut streams |
| Capacity | Benchmarks with production models and traffic shapes | Meets agreed TTFT and TPOT targets at target load |

Do not size GPU capacity from the MacBook numbers.

## Cut-over and rollback
Run the new platform beside the old one, move one tenant's base URL at a time,
and keep keys and aliases identical so that rollback is a base-URL change.
