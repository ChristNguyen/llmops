"""Page 7: system context."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, title, zone


def build() -> Page:
    pg = Page("7 System context", 1500, 820)
    title(pg, "System context", "Who uses the platform and what it depends on.")
    zone(pg, "z", 440, 90, 600, 460, "Platform boundary: the MacBook")
    card(pg, "dev", 40, 130, 260, 80, "Application developers", "agents, RAG, Text-to-SQL\n"
         "through the OpenAI API")
    card(pg, "people", 40, 280, 260, 80, "Researchers and users", "chat UI and dashboards")
    card(pg, "ops", 40, 430, 260, 80, "Platform operators", "make targets, admin API")
    card(pg, "sys", 560, 200, 360, 240, "Self-hosted LLM platform", "OpenAI-compatible API\n"
         "model serving and routing\nidentity, quotas, usage\nobservability")
    card(pg, "hf", 1180, 130, 280, 80, "Hugging Face", "pinned model revisions\n"
         "(download only)")
    card(pg, "reg", 1180, 280, 280, 80, "Image and chart registries", "pinned versions")
    card(pg, "git", 1180, 430, 280, 80, "GitHub (private)", "Argo CD source\n"
         "(needs repository and token)", dashed=True)
    link(pg, "a", "sync", ("dev", "R", 0.5), ("sys", "L", 0.125), "A", (("x", 480), ("y", 230)))
    link(pg, "b", "sync", ("people", "R", 0.5), ("sys", "L", 0.5), "B")
    link(pg, "c", "control", ("ops", "R", 0.5), ("sys", "L", 0.875), "C",
         (("x", 480), ("y", 410)))
    link(pg, "d", "data", ("sys", "R", 0.125), ("hf", "L", 0.5), "D",
         (("x", 1100), ("y", 170)))
    link(pg, "e", "data", ("sys", "R", 0.5), ("reg", "L", 0.5), "D")
    link(pg, "f", "step", ("sys", "R", 0.875), ("git", "L", 0.5), "E",
         (("x", 1100), ("y", 470)))
    legend(pg, 20, 580, ("sync", "control", "data", "step"), (
        "A  Programmatic use with virtual keys",
        "B  Sign-in through the built-in identity provider",
        "C  Operation of the platform",
        "D  Supply chain, outbound, at install time only",
        "E  GitOps, not active until a repository is provided",
    ))
    return pg
