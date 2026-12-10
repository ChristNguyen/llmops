# llmops: self-hosted LLM platform on a MacBook

One OpenAI-compatible API in front of several local models, with tenants,
quotas, SSO, observability and model versioning. The architecture follows a
production GPU Kubernetes platform at reduced capacity. What is real, reduced,
or only configured is listed in [docs/parity-matrix.md](docs/parity-matrix.md).

![Overview](docs/architecture/diagrams/overview.png)

## Requirements
Apple Silicon Mac with 64 GiB memory, about 60 GiB of free disk, and Homebrew
packages: `colima docker docker-buildx kind kubernetes-cli helm jq yq uv
llama.cpp kubeconform trivy syft gitleaks`.

## Quick start
```bash
make bootstrap          # VM, cluster, Python environment
make models             # download and verify pinned models (about 10 GB)
make native-up          # Metal and MLX servers on macOS
make deploy             # PROFILE=local-full (default) or local-minimal
make smoke-test
```
```bash
export LLMOPS_API_KEY="$(cat .secrets/key-research-agents)"
.venv/bin/python examples/chat_streaming.py "What does an API gateway do?"
```
Clients trust `.certs/ca.crt`. Nothing is added to the system trust store.

| URL | What |
|---|---|
| `https://api.llmops.localhost:8443/v1` | OpenAI-compatible API |
| `https://chat.llmops.localhost:8443` | Chat UI (Keycloak sign-in) |
| `https://grafana.llmops.localhost:8443` | Dashboards |
| `https://auth.llmops.localhost:8443` | Keycloak |

## Models
| Alias | Model | Runs on |
|---|---|---|
| `chat-small` | Qwen3.5 0.8B Q8 | pods, CPU, 2-3 replicas |
| `chat-default` | Qwen3.5 2B Q4 (v1 90 %, v2 10 %) | pods, CPU |
| `chat-default-metal` | Qwen3.5 2B Q4 | macOS, Metal |
| `chat-pro` | Qwen3.5 9B 4-bit | macOS, MLX |
| `embed-default`, `rerank-default` | Qwen3 0.6B | pods, CPU |

## Commands
`make help` lists them. Tests: `make test` (unit), `integration-test`,
`security-test`, `benchmark`, `resilience-test`, `validate-production`.

## Safety
- Every script uses its own kubeconfig and the `kind-llmops` context, never your default one.
- Credentials are generated into `.secrets/` (ignored by Git).
- Only `127.0.0.1:8443` is published.
- `make destroy` and `make restore` ask you to type the cluster name.

## Documentation
- [Kế hoạch tự host: tài nguyên, SLO, HA, mạng, engine, cách chạy](docs/self-hosting-plan.md)
- [Demo guide with screenshots](docs/demo.md)
- [Solution architecture](docs/architecture/solution-architecture.md), [diagrams](docs/architecture/diagrams/llmops.drawio), [decisions](docs/adr/)
- [Technology matrix](docs/research/technology-matrix.md), [parity matrix](docs/parity-matrix.md)
- [Operations runbook](docs/runbooks/operations.md), [failure recovery report](docs/runbooks/failure-recovery-report.md)
- [Benchmarks](docs/benchmarks/), [resource report](docs/benchmarks/resource-report.md)
- [Threat model](docs/security/threat-model.md), [assessment](docs/security/assessment.md)
- [Migration to GPUs](docs/production-migration/guide.md), [progress and open items](docs/progress.md), [hạn chế của bản demo](docs/limitations.md), [production phục vụ LLM thế nào](docs/serving-production.md)
