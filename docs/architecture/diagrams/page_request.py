"""Page 2: how one request runs, where it is rejected, retried or rerouted."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, note, title, zone

STEPS = (
    ("tls", "1 Admission (Envoy)", "TLS, request id\nbody and rate limit"),
    ("auth", "2 Identity (LiteLLM)", "virtual key\n(SSO route: JWT at Envoy)"),
    ("policy", "3 Policy", "model allowlist\nRPM, TPM, budget"),
    ("route", "4 Route", "weighted deployment\nof the alias"),
    ("call", "5 Call model server", "stream timeout 60 s\ntotal timeout 120 s"),
    ("reply", "6 Stream reply", "tokens to the client"),
)
REJECTS = (
    ("r-tls", "413 or 429", "too large or too fast"),
    ("r-auth", "401", "missing or invalid credential"),
    ("r-policy", "403 or 429", "model not allowed, limit\nor budget reached"),
)


def build() -> Page:
    pg = Page("2 Request lifecycle", 1500, 900)
    title(pg, "One request: admission, routing, failure handling",
          "Limits are enforced before a model is called. Failures move through retry, "
          "cooldown and fallback.")
    _steps(pg)
    _failures(pg)
    legend(pg, 20, 640, ("sync", "stream", "control", "retry", "obs"), (
        "A  Admission, identity and policy, then routing and the model call",
        "B  Rejections end the request before any model is used",
        "C  Failed call: up to 2 retries, then the alias fallback chain",
        "D  After the reply: spend, metrics and traces, without prompt text",
    ))
    return pg


def _steps(pg: Page) -> None:
    for i, (vid, name, sub) in enumerate(STEPS):
        card(pg, vid, 40 + i * 240, 130, 190, 90, name, sub)
    for (a, _, _), (b, _, _) in zip(STEPS[:4], STEPS[1:5], strict=True):
        link(pg, f"s-{a}", "sync", (a, "R", 0.5), (b, "L", 0.5), "A")
    link(pg, "s-call", "stream", ("call", "R", 0.5), ("reply", "L", 0.5))
    card(pg, "account", 1240, 300, 190, 80, "Account", "spend per key and team\nmetrics, spans")
    link(pg, "s-acc", "obs", ("reply", "B", 0.5), ("account", "T", 0.5), "D")


def _failures(pg: Page) -> None:
    for i, (vid, name, sub) in enumerate(REJECTS):
        card(pg, vid, 40 + i * 240, 300, 190, 80, name, sub, dashed=True)
        link(pg, f"x-{vid}", "control", (STEPS[i][0], "B", 0.5), (vid, "T", 0.5), "B")
    card(pg, "retry", 1000, 300, 190, 80, "Retry", "2 retries; 3 failures cool\na deployment for 20 s")
    card(pg, "fallback", 760, 440, 190, 90, "Fallback alias", "chat-pro to metal to default\n"
         "small and default cover\neach other")
    card(pg, "error", 1000, 540, 190, 70, "Error to client", "408 or 5xx", dashed=True)
    link(pg, "c-fail", "retry", ("call", "B", 0.5), ("retry", "T", 0.5), "C")
    link(pg, "c-again", "retry", ("retry", "L", 0.5), ("route", "B", 0.5), "retry",
         (("x", 855),))
    link(pg, "c-fall", "retry", ("retry", "B", 0.25), ("fallback", "R", 0.5), "exhausted",
         (("y", 485),))
    link(pg, "c-back", "retry", ("fallback", "T", 0.2), ("route", "B", 0.2), "new target")
    link(pg, "c-err", "control", ("retry", "B", 0.75), ("error", "T", 0.75))
    note(pg, "n-cancel", 40, 440, 600, 60, "A client that closes the stream cancels the "
         "generation on the model server (measured: see the failure recovery report). A full "
         "model server queues requests; KEDA adds a chat-small replica.")
