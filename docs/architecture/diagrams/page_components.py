"""Page 8: components of the repository and how they produce the running system."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, title, zone


def build() -> Page:
    pg = Page("8 Components", 1500, 860)
    title(pg, "Components: what the repository contains and what each part produces",
          "Custom code is limited to the catalog renderer, operational scripts and tests.")
    zone(pg, "src", 20, 90, 700, 500, "Git repository")
    zone(pg, "run", 880, 90, 600, 500, "Running system")
    card(pg, "catalog", 50, 140, 200, 70, "catalog.yaml", "models, aliases, policy")
    card(pg, "load", 330, 140, 160, 70, "catalog.py", "parse and validate")
    card(pg, "render", 540, 140, 160, 70, "render.py", "pure functions")
    card(pg, "fetch", 330, 260, 160, 70, "fetch.py", "download, verify,\npublish")
    card(pg, "native", 330, 370, 160, 70, "native.py", "launchd agents")
    card(pg, "tenants", 50, 480, 200, 70, "tenants.yaml", "teams, keys, limits")
    card(pg, "recon", 330, 480, 160, 70, "tenants.py", "reconcile")
    card(pg, "platform", 50, 260, 200, 150, "platform/ and\nenvironments/", "manifests, Helm values,\n"
         "overlays per profile")
    card(pg, "kube", 920, 140, 240, 70, "Kubernetes objects", "inference, gateway config")
    card(pg, "store", 920, 260, 240, 70, "Model store", "SeaweedFS")
    card(pg, "mac", 920, 370, 240, 70, "macOS servers", "Metal and MLX")
    card(pg, "gw", 920, 480, 240, 70, "LiteLLM database", "teams and keys")
    card(pg, "stack", 1220, 260, 230, 70, "Platform services", "gateway, identity,\ntelemetry")
    link(pg, "a", "step", ("catalog", "R", 0.5), ("load", "L", 0.5), "A")
    link(pg, "b", "step", ("load", "R", 0.5), ("render", "L", 0.5), "A")
    link(pg, "c", "data", ("render", "R", 0.5), ("kube", "L", 0.5), "A manifests")
    link(pg, "d", "step", ("load", "B", 0.5), ("fetch", "T", 0.5), "B")
    link(pg, "e", "data", ("fetch", "R", 0.5), ("store", "L", 0.5), "B files")
    link(pg, "f", "data", ("native", "R", 0.5), ("mac", "L", 0.5), "C plists")
    link(pg, "g", "step", ("tenants", "R", 0.5), ("recon", "L", 0.5), "D")
    link(pg, "h", "data", ("recon", "R", 0.5), ("gw", "L", 0.5), "D admin API")
    link(pg, "i", "data", ("platform", "L", 0.5), ("stack", "B", 0.5), "E apply",
         (("x", 35), ("y", 559), ("x", 1335)), t=0.5)
    legend(pg, 20, 620, ("step", "data"), (
        "A  Catalog to rendered manifests (make render, make deploy)",
        "B  Pinned model files to the object store (make models, deploy)",
        "C  Native servers (make native-up)",
        "D  Tenants and keys (make tenants)",
        "E  Helm releases and Kustomize overlays (make deploy)",
    ))
    return pg
