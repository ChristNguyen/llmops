# Technology matrix

Researched 2026-12-10 from vendor documentation and release pages. One component
per responsibility. "Pinned" is what this repository deploys.

| Responsibility | Selected | Pinned | Release source | Licence | Not selected |
|---|---|---|---|---|---|
| Linux VM | Colima | 0.10.3 | [notes](https://github.com/abiosoft/colima/releases/tag/v0.10.3) | MIT | Docker Desktop, OrbStack |
| Kubernetes | kind | 0.33.0, node 1.36.4 | [notes](https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0) | Apache-2.0 | k3d, minikube |
| Access plane | Envoy Gateway | 1.10.1 | [notes](https://github.com/envoyproxy/gateway/releases/tag/v1.10.1) | Apache-2.0 | Kong, APISIX |
| Certificates | cert-manager | 1.21.3 | [notes](https://github.com/cert-manager/cert-manager/releases/tag/v1.21.3) | Apache-2.0 | mkcert (edits the host trust store) |
| LLM gateway | LiteLLM Proxy OSS | 1.108.29 (LTS) | [releases](https://github.com/BerriAI/litellm/releases) | MIT (outside enterprise/) | Envoy AI Gateway |
| CPU and Metal inference | llama.cpp server | 1.1.1 (build 12977) | [releases](https://github.com/ggml-org/llama.cpp/releases) | MIT | Ollama |
| MLX inference | mlx-lm | 0.32.2 | [notes](https://github.com/ml-explore/mlx-lm/releases/tag/v0.32.2) | MIT | vllm-metal |
| PostgreSQL operator | CloudNativePG | chart 0.29.2 | [charts](https://github.com/cloudnative-pg/charts/releases) | Apache-2.0 | Bitnami chart |
| Cache | Valkey | chart 1.1.1 | [notes](https://github.com/valkey-io/valkey-helm/releases/tag/valkey-1.1.1) | BSD-3 | Redis 8 |
| Object store | SeaweedFS | 4.57 | [notes](https://github.com/seaweedfs/seaweedfs/releases/tag/4.57) | Apache-2.0 | MinIO (archived), Garage |
| Identity | Keycloak | 26.8.2 | [notes](https://github.com/keycloak/keycloak/releases/tag/26.8.2) | Apache-2.0 | Dex |
| Chat UI | Open WebUI | 0.14.0 | [notes](https://github.com/open-webui/open-webui/releases/tag/v0.14.0) | Open WebUI License | LibreChat |
| Metrics and alerts | kube-prometheus-stack | 94.7.1 | [charts](https://github.com/prometheus-community/helm-charts/releases) | Apache-2.0 | VictoriaMetrics |
| Logs | Loki | chart 22.0.0 | [repository](https://github.com/grafana-community/helm-charts) | AGPL-3.0 | OpenSearch |
| Traces | Tempo | chart 3.2.1 | [repository](https://github.com/grafana-community/helm-charts) | AGPL-3.0 | Jaeger |
| Telemetry pipeline | OpenTelemetry Collector | chart 0.184.3 | [charts](https://github.com/open-telemetry/opentelemetry-helm-charts/releases) | Apache-2.0 | Promtail |
| Autoscaling | KEDA | 2.21.1 | [notes](https://github.com/kedacore/keda/releases/tag/v2.21.1) | Apache-2.0 | HPA with an adapter |
| GitOps | Argo CD | chart 10.20.9 (3.6.6) | [notes](https://github.com/argoproj/argo-cd/releases/tag/v3.6.6) | Apache-2.0 | Flux |
| Production serving | KServe LLMInferenceService | 0.21.0 | [notes](https://github.com/kserve/kserve/releases/tag/v0.21.0) | Apache-2.0 | raw Deployments |
| Production engine | vLLM (via KServe images) | KServe 0.21 default | [notes](https://github.com/vllm-project/vllm/releases/tag/v0.35.0) | Apache-2.0 | SGLang, TensorRT-LLM |
| GPU enablement | NVIDIA GPU Operator | 26.7.3 | [notes](https://github.com/NVIDIA/gpu-operator/releases/tag/v26.7.3) | Apache-2.0 | device plugin alone |

Notes
- Loki, Tempo and Grafana are AGPL-3.0. They are used unmodified as services; a
  legal review is needed before redistributing or modifying them.
- Open WebUI's licence restricts removing its branding above 50 users. See
  [licensing](../security/licensing.md).
- LiteLLM Enterprise features are not used:
  <https://docs.litellm.ai/docs/enterprise>.
