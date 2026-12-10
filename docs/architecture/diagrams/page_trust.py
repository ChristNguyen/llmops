"""Page 3: who authenticates, who decides, who enforces, what is untrusted."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, title, zone


def build() -> Page:
    pg = Page("3 Authorization and trust", 1500, 900)
    title(pg, "Authorization and trust boundaries",
          "Identity is checked at the gateway layers. Model output and retrieved text are "
          "data and never grant anything.")
    zone(pg, "z-out", 20, 90, 280, 520, "Untrusted: clients and their input")
    zone(pg, "z-edge", 340, 90, 280, 520, "Boundary 1: edge enforcement")
    zone(pg, "z-gw", 660, 90, 280, 520, "Boundary 2: policy decision and enforcement")
    zone(pg, "z-model", 980, 90, 230, 520, "Boundary 3: model servers, no egress")
    zone(pg, "z-data", 1250, 90, 230, 520, "Data: gateway and identity only")
    card(pg, "app", 40, 150, 240, 70, "Application", "virtual key (+ client token on /sso)")
    card(pg, "user", 40, 450, 240, 70, "Person", "OIDC session in UI and Grafana")
    card(pg, "admin", 40, 300, 240, 70, "Platform admin", "admin token and master key")
    card(pg, "pub", 360, 150, 240, 70, "Public route /v1", "removes identity headers")
    card(pg, "sso", 360, 450, 240, 70, "SSO route /sso/v1", "JWT checked, tenant claim")
    card(pg, "adm", 360, 300, 240, 70, "Admin routes", "JWT role platform-admin")
    card(pg, "llm", 680, 150, 240, 220, "LiteLLM", "key to team\nmodel allowlist\n"
         "rate limits and budgets\nmanagement API needs the\nmaster key as well")
    card(pg, "kc", 680, 520, 240, 70, "Keycloak", "issues and signs tokens")
    card(pg, "model", 1000, 150, 190, 220, "Model servers", "shared inference key\n"
         "(mlx_lm: none)\nreach only DNS and\nthe model store")
    card(pg, "db", 1270, 150, 190, 70, "PostgreSQL", "hashed keys, spend")
    card(pg, "store", 1270, 300, 190, 70, "SeaweedFS", "pods read only")
    link(pg, "a", "sync", ("app", "R", 0.5), ("pub", "L", 0.5), "A")
    link(pg, "b", "sync", ("user", "R", 0.5), ("sso", "L", 0.5), "B")
    link(pg, "c", "control", ("admin", "R", 0.5), ("adm", "L", 0.5), "C")
    link(pg, "a2", "sync", ("pub", "R", 0.5), ("llm", "L", 0.16), "A")
    link(pg, "b2", "sync", ("sso", "R", 0.5), ("llm", "L", 0.93), "B",
         (("x", 640), ("y", 354.6)))
    link(pg, "c2", "control", ("adm", "R", 0.5), ("llm", "L", 185 / 220), "C")
    link(pg, "d", "sync", ("llm", "R", 0.5), ("model", "L", 0.5), "D")
    link(pg, "e", "data", ("llm", "T", 0.5), ("db", "T", 0.5), "E", (("y", 72), ("x", 1365)))
    link(pg, "f", "data", ("model", "R", 185 / 220), ("store", "L", 0.5), "F")
    link(pg, "g", "control", ("kc", "L", 0.5), ("sso", "B", 0.5), "keys (JWKS)",
         (("x", 480),))
    legend(pg, 20, 640, ("sync", "data", "control"), (
        "A  Application with a virtual key",
        "B  Signed-in person: token validated at the edge, then the key",
        "C  Administration: two independent secrets",
        "D  Only the gateway talks to model servers (NetworkPolicy)",
        "E  Keys are stored hashed; prompts are not stored",
        "F  Inference pods hold a read-only store identity",
    ))
    return pg
