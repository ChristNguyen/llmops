"""Page 4: model lifecycle from catalog entry to rollback."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, note, title

TOP = (
    ("add", "1 Catalog entry", "repo, revision, SHA-256\nlicence, approval"),
    ("check", "2 Validate", "approved, licence allowed\nresources, aliases"),
    ("get", "3 Download", "pinned revision\nverify SHA-256"),
    ("put", "4 Publish", "SeaweedFS, by\nartifact and revision"),
    ("render", "5 Render", "manifests and routing\ncommitted to Git"),
)
BOTTOM = (
    ("deploy", "6 Deploy", "init container verifies\nthe SHA-256 again"),
    ("canary", "7 Canary", "10 % weight on the\nnew version"),
    ("promote", "8 Promote", "move the weight\nremove the old target"),
)


def build() -> Page:
    pg = Page("4 Model lifecycle", 1500, 800)
    title(pg, "Model lifecycle", "The catalog is the registry. A rollback is a Git revert "
          "followed by render and deploy.")
    for i, (vid, name, sub) in enumerate(TOP):
        card(pg, vid, 40 + i * 270, 120, 200, 80, name, sub)
    for i, (vid, name, sub) in enumerate(BOTTOM):
        card(pg, vid, 1120 - i * 270, 300, 200, 80, name, sub)
    card(pg, "reject", 310, 300, 200, 80, "Reject", "render fails, nothing\nchanges", dashed=True)
    card(pg, "rollback", 580, 460, 200, 70, "Roll back", "revert, render, deploy", dashed=True)
    for (a, _, _), (b, _, _) in zip(TOP[:-1], TOP[1:], strict=True):
        link(pg, f"t-{a}", "step", (a, "R", 0.5), (b, "L", 0.5))
    link(pg, "t-down", "step", ("render", "B", 0.5), ("deploy", "T", 0.5))
    link(pg, "t-canary", "step", ("deploy", "L", 0.5), ("canary", "R", 0.5))
    link(pg, "t-promote", "step", ("canary", "L", 0.5), ("promote", "R", 0.5))
    link(pg, "t-reject", "retry", ("check", "B", 0.5), ("reject", "T", 0.5), "invalid")
    link(pg, "t-bad", "retry", ("canary", "B", 0.5), ("rollback", "R", 0.5), "bad",
         (("y", 495),))
    note(pg, "n1", 820, 520, 600, 50, "A wrong checksum stops the new pod in its init "
         "container; the old pods keep serving (maxUnavailable 0).")
    legend(pg, 20, 570, ("step", "retry"), (
        "1 to 5 run on the workstation and are reviewed as a Git diff",
        "6 to 8 change what serves traffic",
    ))
    return pg
