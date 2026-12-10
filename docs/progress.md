# Progress and open items

State on 2026-12-11. What each capability is worth against production is in the
[parity matrix](parity-matrix.md).

## Added on 2026-12-11 and tried on the running platform

| Feature | How to use | Observed |
|---|---|---|
| Input guardrail | always on at the gateway | injection answered with 400; email and phone masked |
| Retrieval over `docs/` | `make rag-index`, `make rag-ask Q="..."` | 72 chunks indexed, answer with sources |
| Release gate | `make eval MODEL=<alias>` | `chat-pro` 100%, `chat-default-metal` 90% |
| Cost per million tokens | `make cost PRICE=<per hour>` | from the stored benchmark throughput |
| Feedback summary | `make feedback` | runs; no ratings given yet |
| GPU utilisation and memory | Grafana, inference dashboard | scraped by Prometheus |
| Two gateway replicas | `local-full` | one on each kind worker |
| Latency-based autoscaling | `chat-small-v1` | trigger active; scale-out not provoked |
| CI | every push | passed on GitHub |

## Open

- **Argo CD**: 14 applications are registered from GitHub with automated sync off
  (`GITOPS_SYNC=manual make gitops`); none has been synced. Before turning it on:
  - a sync with prune would delete Helm hook objects of `eg` and `argocd`,
    including Envoy Gateway's topology-injector mutating webhook;
  - the `argocd` application manages Argo CD itself, including `argocd-secret`;
  - Argo CD excludes `EndpointSlice` by default, so a GitOps-only cluster would
    have no backend for the macOS model servers.
  Once sync is automated, change the platform through Git, not `make deploy`.
- **Tests**: the live integration and security suites have not run since the
  deploy that turned on the guardrail and lowered gateway retries from 2 to 1.
- **Resilience**: 4 of 13 scenarios have results
  ([report](runbooks/failure-recovery-report.md)).
- **Restore**: `make backup` works; restore has never been run.
- **Fine-tuning**: dropped on request. The one run was stopped at 50 of 200
  iterations when the laptop ran out of memory, so there is no scored adapter.
- **Not built**: speculative decoding, GPU-in-pod profile, GPU partitioning,
  disaggregated serving.
