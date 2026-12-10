"""Page 5: where everything runs on the Mac."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, note, title, zone


def build() -> Page:
    pg = Page("5 Deployment", 1500, 960)
    title(pg, "Deployment on the MacBook (M1 Max, 64 GiB)",
          "One laptop, one VM, three kind nodes. No independent failure domains.")
    zone(pg, "mac", 20, 80, 1460, 620, "macOS 26 host")
    zone(pg, "vm", 40, 110, 1100, 560, "Colima VM, profile llmops: 6 vCPU, 24 GiB, vz and virtiofs")
    zone(pg, "n0", 60, 150, 330, 480, "control-plane node (publishes 127.0.0.1:8443)")
    zone(pg, "n1", 420, 150, 330, 480, "worker: platform pool")
    zone(pg, "n2", 780, 150, 330, 480, "worker: inference pool")
    card(pg, "cp", 90, 190, 270, 60, "Kubernetes 1.36 control plane", "API server, etcd, scheduler")
    card(pg, "np", 90, 280, 270, 60, "NodePort 30443", "Envoy data plane service")
    card(pg, "pl", 450, 190, 270, 300, "Platform namespaces", "envoy-gateway-system\n"
         "llm-gateway, platform-data\nidentity, llm-apps\nobservability, keda, argocd\n"
         "cert-manager, cnpg-system\n\nplacement is preferred,\nnot required")
    card(pg, "inf", 810, 190, 270, 300, "llm-inference", "llama.cpp pods\nchat-small x2-3\n"
         "chat-default v1, v2\nembed, rerank\n\nmodels in emptyDir,\nfetched at start")
    card(pg, "native", 1180, 190, 270, 130, "launchd user agents", "llama-server (Metal) :18081\n"
         "mlx_lm.server :18082\nbound to 127.0.0.1")
    card(pg, "cache", 1180, 380, 270, 90, "~/.llmops", "model cache, venv, logs\nbackups")
    card(pg, "user", 1180, 560, 270, 60, "Browser, SDK, curl", "*.llmops.localhost")
    link(pg, "a", "sync", ("user", "B", 0.5), ("np", "B", 0.5), "A 127.0.0.1:8443",
         (("y", 652), ("x", 225)))
    link(pg, "b", "sync", ("pl", "T", 0.8), ("native", "T", 0.5), "B 192.168.5.2",
         (("y", 135), ("x", 1315)))
    link(pg, "c", "data", ("cache", "T", 0.5), ("native", "B", 0.5), "C")
    note(pg, "n-b", 1180, 490, 270, 36, "Called by the gateway pods only (llm-gateway).")
    legend(pg, 20, 730, ("sync", "data"), (
        "A  The only published port, on loopback",
        "B  Gateway to native servers through the VM host gateway",
        "C  Native servers read weights from the host cache",
    ))
    return pg
