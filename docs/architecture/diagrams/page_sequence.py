"""Page 9: sequence of one streamed chat request."""

from __future__ import annotations

from drawio_build import Edge, Page
from kit import EDGE_BASE, FLOWS, card, legend, note, title

LANES = ("Client", "Envoy", "LiteLLM", "Valkey", "Model server", "PostgreSQL", "Telemetry")
MESSAGES = (
    (0, 1, "sync", "1 POST /v1/chat/completions (TLS, key)"),
    (1, 2, "sync", "2 forward with x-request-id"),
    (2, 5, "data", "3 look up key, team, budget (cached)"),
    (2, 3, "data", "4 check and count rate limits"),
    (2, 4, "sync", "5 call the chosen deployment"),
    (4, 2, "stream", "6 token chunks"),
    (2, 1, "stream", "7 chunks"),
    (1, 0, "stream", "8 chunks"),
    (2, 5, "data", "9 spend, written in batches, no prompt"),
    (1, 6, "obs", "10 access log, span"),
    (2, 6, "obs", "11 spans and metrics, no prompt"),
)


def build() -> Page:
    pg = Page("9 Request sequence", 1500, 900)
    title(pg, "One streamed chat completion", "Success path. Rejections and retries are on "
          "page 2.")
    xs = [40 + i * 215 for i in range(len(LANES))]
    for i, (x, name) in enumerate(zip(xs, LANES, strict=True)):
        card(pg, f"lane-{i}", x, 80, 140, 40, name)
        style = "endArrow=none;dashed=1;strokeColor=#94A3B8;html=1;"
        pg.connect(Edge(f"life-{i}", None, None, style, [(x + 70, 120), (x + 70, 660)]))
    for n, (a, b, flow, text) in enumerate(MESSAGES):
        y = 160 + n * 45
        ends = [(xs[a] + 70, y), (xs[b] + 70, y)]
        pg.connect(Edge(f"m-{n}", None, None, EDGE_BASE + FLOWS[flow][0], ends, "", flow))
        left = min(xs[a], xs[b]) + 94
        note(pg, f"t-{n}", left, y - 20, 330, 18, text)
    legend(pg, 20, 690, ("sync", "stream", "data", "obs"), (
        "Steps 1 to 5 happen before the first token",
        "Steps 6 to 8 repeat per token chunk",
        "Steps 9 to 11 do not delay the reply",
    ))
    return pg
