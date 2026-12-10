"""Page 6: production GPU target. Configuration only."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, note, title, zone


def build() -> Page:
    pg = Page("6 Production GPU (configured)", 1500, 860)
    title(pg, "Production target on NVIDIA GPUs: CONFIGURED, never executed",
          "Same API and aliases. Validated for schema only (make validate-production).")
    zone(pg, "z-k8s", 260, 90, 1220, 480, "GPU Kubernetes cluster, multiple zones")
    card(pg, "client", 20, 220, 200, 70, "Clients", "unchanged base URL shape")
    card(pg, "envoy", 290, 220, 200, 70, "Envoy Gateway x3", "LoadBalancer, enterprise TLS")
    card(pg, "llm", 540, 220, 200, 70, "LiteLLM x3", "PDB, zone spread")
    card(pg, "igw", 790, 220, 200, 70, "Inference gateway", "llm-d scheduler,\nInferencePool")
    card(pg, "vllm", 1040, 160, 200, 80, "vLLM pods", "LLMInferenceService\nnvidia.com/gpu, KEDA")
    card(pg, "pro", 1040, 280, 200, 70, "chat-pro", "tensor parallel, 2 GPUs")
    card(pg, "multi", 1040, 390, 200, 80, "Multi-node example", "DP, EP over RDMA\n"
         "not in the kustomization", dashed=True)
    card(pg, "op", 1280, 160, 180, 80, "GPU Operator", "driver, device plugin,\nDCGM metrics")
    card(pg, "db", 540, 420, 200, 70, "PostgreSQL x3", "WAL archive to S3")
    card(pg, "s3", 790, 420, 200, 70, "Enterprise S3", "versioned model store")
    link(pg, "a", "sync", ("client", "R", 0.5), ("envoy", "L", 0.5), "A")
    link(pg, "a2", "sync", ("envoy", "R", 0.5), ("llm", "L", 0.5), "A")
    link(pg, "a3", "sync", ("llm", "R", 0.5), ("igw", "L", 0.5), "A")
    link(pg, "a4", "sync", ("igw", "R", 0.214), ("vllm", "L", 0.938), "A")
    link(pg, "a5", "sync", ("igw", "R", 0.786), ("pro", "L", 0.214), "A",
         (("x", 1015), ("y", 295)))
    link(pg, "d", "data", ("llm", "B", 0.5), ("db", "T", 0.5), "B")
    link(pg, "m", "data", ("s3", "R", 0.5), ("pro", "B", 0.25), "C",
         (("x", 1015), ("y", 370), ("x", 1090)))
    link(pg, "o", "control", ("op", "L", 0.5), ("vllm", "R", 0.5), "D")
    note(pg, "n", 290, 510, 700, 40, "Everything on this page is a manifest or a values "
         "file. No GPU, vLLM, KServe or distributed behaviour has been run.")
    legend(pg, 20, 610, ("sync", "data", "control"), (
        "A  Same OpenAI-compatible request path",
        "B  Gateway state with high availability",
        "C  Weights from the enterprise object store",
        "D  GPU enablement and metrics",
    ))
    return pg
