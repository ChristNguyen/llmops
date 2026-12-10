# Demo guide

Every web UI of `local-full`, with screenshots taken by `make screenshots` on the
MacBook (Apple M1 Max). The target needs a deployed cluster, `make native-up` and
Google Chrome; it uses a throwaway Chrome profile and a temporary chat.

## Before the demo

- Plug in the laptop and run `make status`.
- The browser warns about the certificate: the platform CA is private to this machine.
- Passwords are files in `.secrets/`. Copy one without showing it:
  `pbcopy < .secrets/kc-user-alice-password`.

| UI | Address | Sign in |
|---|---|---|
| Chat (Open WebUI) | https://chat.llmops.localhost:8443 | `alice`, `kc-user-alice-password` |
| Grafana | https://grafana.llmops.localhost:8443 | `admin`, `grafana-admin-password` |
| LiteLLM admin | http://127.0.0.1:4000/ui | `admin`, `litellm-master-key` |
| Prometheus | http://127.0.0.1:9090 | none |
| Alertmanager | http://127.0.0.1:9093 | none |

The last three are reachable only through a tunnel from this machine:

```bash
source scripts/lib/env.sh
kc -n llm-gateway port-forward svc/litellm 4000:4000 &
kc -n observability port-forward svc/kps-prometheus 9090:9090 &
kc -n observability port-forward svc/kps-alertmanager 9093:9093 &
```

## Chat on the Apple GPU

`chat-pro` (MLX) and `chat-default-metal` (llama.cpp Metal) run on the GPU, as
macOS processes behind the same gateway as the in-cluster models.

![Answer from chat-pro](screenshots/01-chat-gpu-answer.png)

![Models available to the demo team](screenshots/02-chat-model-list.png)

## Grafana

Platform overview: replicas, ingress traffic, firing alerts, resource use.

![Platform overview](screenshots/03-grafana-overview.png)

Gateway: requests, errors, latency, tokens and spend per team, routing, fallbacks.

![Gateway dashboard](screenshots/04-grafana-gateway.png)

Inference backends: tokens per second, queue, time to first token, and Apple GPU utilisation and memory.

![Inference dashboard](screenshots/05-grafana-inference.png)

## Gateway administration (LiteLLM)

Teams with their budgets, deployed models with their prices, and usage.

![Teams](screenshots/06-litellm-teams.png)

![Models and endpoints](screenshots/07-litellm-models.png)

![Usage](screenshots/08-litellm-usage.png)

Lasting changes belong in the repository (`models/catalog/catalog.yaml`,
`platform/identity/tenants.yaml`), not in this UI.

## Metrics and alerts

![Generated tokens per second from Metal](screenshots/09-prometheus-tokens.png)

`Watchdog` is expected to be firing: it proves the alert path is alive.

![Alertmanager](screenshots/10-alertmanager.png)

## What the screens do not show

- GPU figures come from macOS counters for the whole machine, so other programs
  using the GPU appear in them.
- On the inference dashboard, tokens per second, processing and queue panels cover
  llama.cpp only. Time to first token is measured at the gateway and includes
  `chat-pro` (MLX).
- Argo CD lists the applications with automated sync off, so they show
  `OutOfSync`. The Keycloak admin console is not exposed.
- A new question to `chat-pro` from the chat UI can take about 13 seconds to start
  answering: Open WebUI sends about 5,000 prompt tokens, a plain API call 19. A
  repeated prompt is served from cache and starts in under a second.
- The red banner "Environment-credential login is enabled" on the LiteLLM pages is
  accurate: this admin UI signs in with the master key, a shared static secret.
  LiteLLM advises creating a named admin account and then setting
  `general_settings.disable_env_credential_login: true`. Not done here.
