"""Page 1: layered overview of the local platform."""

from __future__ import annotations

from drawio_build import Page
from kit import card, layer, legend, link, note, title, zone


def build() -> Page:
    pg = Page("1 Overview", 1780, 1520)
    title(pg, "Enterprise self-hosted LLM platform, local profile (local-full)",
          "One OpenAI-compatible API. Kubernetes (kind) for platform and CPU serving, "
          "macOS processes for Metal and MLX inference.")
    _bands(pg)
    _layers(pg)
    _components(pg)
    _flows(pg)
    legend(pg, 20, 1270, ("sync", "stream", "data", "control", "obs"), (
        "A  Client to Envoy (TLS) to LiteLLM to an in-cluster model server",
        "B  LiteLLM to a native macOS server through the Lima host gateway",
        "C  Tokens stream back along the same path",
        "D  Gateway state (keys, spend, limits) and model files for pods",
        "E  Sign-in and token validation against Keycloak",
        "F  Metrics, logs and traces",
    ))
    return pg


def _bands(pg: Page) -> None:
    zone(pg, "client-zone", 12, 250, 232, 640, "Untrusted clients")
    zone(pg, "cluster-zone", 272, 250, 1496, 600, "kind cluster in the Colima VM: "
         "default-deny NetworkPolicy, private CA")
    zone(pg, "host-zone", 852, 900, 600, 140, "macOS host: loopback only, outside the cluster")
    layer(pg, "security", 7, "Identity and security", 20, 70, 1748, 150)
    layer(pg, "observe", 8, "Observability", 20, 1080, 1748, 160)


def _layers(pg: Page) -> None:
    layer(pg, "l1", 1, "Clients", 20, 270, 216, 580)
    layer(pg, "l2", 2, "Access plane", 292, 270, 232, 560)
    layer(pg, "l3", 3, "LLM gateway", 576, 270, 232, 560)
    layer(pg, "l4", 4, "Model serving", 860, 270, 260, 560)
    layer(pg, "l5", 5, "Inference runtime", 1188, 270, 260, 560)
    layer(pg, "l6", 6, "State", 1516, 270, 232, 560)


def _components(pg: Page) -> None:
    card(pg, "sdk", 36, 330, 184, 64, "SDK and CLI apps", "agents, RAG, curl")
    card(pg, "browser", 36, 530, 184, 64, "Browser", "chat and dashboards")
    card(pg, "envoy", 308, 330, 200, 110, "Envoy Gateway",
         "TLS :8443 on loopback\nrate limit, 1 MiB body\nrequest id, JWT routes")
    card(pg, "webui", 308, 530, 200, 64, "Open WebUI", "chat app, OIDC sign-in")
    card(pg, "litellm", 592, 330, 200, 264, "LiteLLM Proxy (OSS)",
         "virtual keys, teams\nmodel allowlist\nRPM, TPM, budgets\naliases and weights\n"
         "retry, timeout, fallback\nspend, no prompt storage")
    card(pg, "s-small", 880, 330, 220, 56, "chat-small Service", "2 to 3 replicas (KEDA)")
    card(pg, "s-default", 880, 412, 220, 56, "chat-default Services", "v1 90 %, v2 10 %")
    card(pg, "s-aux", 880, 494, 220, 56, "embed and rerank", "Services")
    card(pg, "s-native", 880, 640, 220, 64, "Native endpoint Services",
         "EndpointSlice 192.168.5.2")
    card(pg, "p-small", 1208, 330, 220, 56, "llama.cpp pods", "Qwen3.5 0.8B, CPU")
    card(pg, "p-default", 1208, 412, 220, 56, "llama.cpp pods", "Qwen3.5 2B, CPU")
    card(pg, "p-aux", 1208, 494, 220, 56, "llama.cpp pods", "embedding, reranker, CPU")
    card(pg, "metal", 880, 930, 240, 64, "llama.cpp Metal", "Qwen3.5 2B on the Apple GPU")
    card(pg, "mlx", 1188, 930, 240, 64, "mlx_lm server", "Qwen3.5 9B 4-bit (chat-pro)")
    card(pg, "pg", 1532, 330, 200, 64, "PostgreSQL (CNPG)", "keys, spend, Keycloak")
    card(pg, "s3", 1532, 494, 200, 56, "SeaweedFS (S3)", "model files by revision")
    card(pg, "valkey", 1532, 412, 200, 56, "Valkey", "rate limits, router state")
    card(pg, "keycloak", 308, 112, 200, 76, "Keycloak", "realm as code\nroles, client tokens")
    card(pg, "ca", 592, 112, 200, 76, "cert-manager", "private CA, gateway cert")
    card(pg, "netpol", 880, 112, 240, 76, "NetworkPolicy", "default deny, no route\nto the Mac")
    card(pg, "catalog", 1188, 112, 260, 76, "Model catalog in Git",
         "licence, approval, SHA-256\nrenders manifests")
    card(pg, "otel", 308, 1140, 200, 64, "OTel Collector", "logs and traces")
    card(pg, "tempo", 592, 1140, 200, 64, "Tempo and Loki", "traces and logs")
    card(pg, "prom", 880, 1140, 240, 64, "Prometheus, Alertmanager", "metrics and alerts")
    card(pg, "grafana", 1188, 1140, 260, 64, "Grafana", "dashboards, OIDC")
    note(pg, "n1", 36, 640, 190, 90, "Clients hold only a virtual key, or sign in "
         "through Keycloak. No client reaches a model server directly.")


def _flows(pg: Page) -> None:
    link(pg, "a1", "sync", ("sdk", "R", 0.5), ("envoy", "L", 0.29), "A HTTPS")
    link(pg, "a2", "sync", ("browser", "R", 0.5), ("envoy", "L", 0.9), "A",
         (("x", 264), ("y", 429)), t=0.2)
    link(pg, "a3", "sync", ("envoy", "B", 0.5), ("webui", "T", 0.5), "chat host")
    link(pg, "a4", "sync", ("webui", "R", 0.5), ("litellm", "L", 0.879), "A")
    link(pg, "a5", "sync", ("envoy", "R", 0.29), ("litellm", "L", 0.121), "A")
    link(pg, "c1", "stream", ("litellm", "L", 0.3), ("envoy", "R", 0.72), "C")
    link(pg, "a6", "sync", ("litellm", "R", 0.106), ("s-small", "L", 0.5), "A")
    link(pg, "a7", "sync", ("litellm", "R", 0.417), ("s-default", "L", 0.5), "A")
    link(pg, "a8", "sync", ("litellm", "R", 0.727), ("s-aux", "L", 0.5), "A")
    link(pg, "b1", "sync", ("litellm", "R", 0.9), ("s-native", "L", 0.5), "B",
         (("x", 836), ("y", 672)))
    for name in ("small", "default", "aux"):
        link(pg, f"to-{name}", "sync", (f"s-{name}", "R", 0.5), (f"p-{name}", "L", 0.5))
    link(pg, "b2", "sync", ("s-native", "B", 0.5), ("metal", "T", 0.458), "B")
    link(pg, "b3", "sync", ("s-native", "B", 0.8), ("mlx", "T", 0.5), "B",
         (("y", 872), ("x", 1308)))
    link(pg, "d1", "data", ("litellm", "T", 0.8), ("valkey", "L", 0.5), "D limits",
         (("y", 262), ("x", 1490), ("y", 440)), t=0.6)
    link(pg, "d2", "data", ("litellm", "T", 0.5), ("pg", "L", 0.5), "D keys, spend",
         (("y", 250), ("x", 1502), ("y", 362)), t=0.3)
    link(pg, "d3", "data", ("p-aux", "R", 0.5), ("s3", "L", 0.5), "D models")
    link(pg, "e1", "control", ("envoy", "T", 0.5), ("keycloak", "B", 0.5), "E JWKS, login")
    link(pg, "f1", "obs", ("l2", "B", 0.5), ("otel", "T", 0.5), "F", (), t=0.8)
    link(pg, "f2", "obs", ("otel", "R", 0.5), ("tempo", "L", 0.5), "F")
    link(pg, "f3", "obs", ("l3", "B", 0.5), ("prom", "T", 0.2), "F metrics",
         (("y", 1060), ("x", 928)), t=0.4)
    link(pg, "f4", "obs", ("prom", "R", 0.5), ("grafana", "L", 0.5), "F")
