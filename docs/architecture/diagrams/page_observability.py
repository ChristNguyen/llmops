"""Page 10: metrics, logs and traces."""

from __future__ import annotations

from drawio_build import Page
from kit import card, legend, link, note, title, zone


def build() -> Page:
    pg = Page("10 Observability", 1500, 880)
    title(pg, "Observability: what is collected, where it goes", "No prompt or response "
          "text is collected.")
    zone(pg, "z-src", 20, 90, 320, 520, "Sources")
    zone(pg, "z-col", 420, 90, 300, 520, "Collection")
    zone(pg, "z-store", 800, 90, 300, 520, "Storage")
    zone(pg, "z-use", 1180, 90, 300, 520, "Use")
    card(pg, "logs", 50, 130, 260, 80, "Container logs", "Envoy access log (JSON),\n"
         "gateway, model servers")
    card(pg, "spans", 50, 270, 260, 70, "Trace spans", "Envoy and LiteLLM (OTLP)")
    card(pg, "metrics", 50, 400, 260, 110, "Metrics endpoints", "LiteLLM, llama.cpp,\n"
         "Metal server, Envoy,\nnodes, PostgreSQL, SeaweedFS")
    card(pg, "otel", 440, 200, 260, 80, "OTel Collector agent", "one per worker node")
    card(pg, "prom", 440, 420, 260, 70, "Prometheus", "scrapes by monitor objects")
    card(pg, "loki", 820, 130, 260, 70, "Loki", "logs")
    card(pg, "tempo", 820, 270, 260, 70, "Tempo", "traces")
    card(pg, "tsdb", 820, 420, 260, 70, "Prometheus TSDB", "series and alert rules")
    card(pg, "graf", 1200, 200, 260, 90, "Grafana", "3 dashboards, Explore\nOIDC sign-in")
    card(pg, "am", 1200, 420, 260, 70, "Alertmanager", "8 platform alerts")
    link(pg, "a", "obs", ("logs", "R", 0.5), ("otel", "L", 0.25), "A",
         (("x", 380), ("y", 220)))
    link(pg, "b", "obs", ("spans", "R", 0.5), ("otel", "L", 0.75), "B",
         (("x", 380), ("y", 260)))
    link(pg, "c", "obs", ("metrics", "R", 0.318), ("prom", "L", 0.5), "C",
         (("x", 380), ("y", 455)))
    link(pg, "d", "obs", ("otel", "R", 0.25), ("loki", "L", 0.5), "A",
         (("x", 760), ("y", 165)))
    link(pg, "e", "obs", ("otel", "R", 0.75), ("tempo", "L", 0.5), "B",
         (("x", 760), ("y", 305)))
    link(pg, "f", "obs", ("prom", "R", 0.5), ("tsdb", "L", 0.5), "C")
    link(pg, "g", "data", ("loki", "R", 0.5), ("graf", "L", 0.18), "D",
         (("x", 1140), ("y", 216.2)))
    link(pg, "h", "data", ("tempo", "R", 0.5), ("graf", "L", 0.7), "D",
         (("x", 1140), ("y", 263)))
    link(pg, "i", "data", ("tsdb", "R", 0.286), ("graf", "B", 0.5), "D",
         (("x", 1160), ("y", 440), ("y", 360), ("x", 1330)))
    link(pg, "j", "control", ("tsdb", "R", 0.714), ("am", "L", 0.714), "E")
    note(pg, "n", 440, 530, 640, 40, "One request id appears in the Envoy log line and on "
         "the trace, which joins Envoy and gateway spans.")
    legend(pg, 20, 640, ("obs", "data", "control"), (
        "A  Logs",
        "B  Traces",
        "C  Metrics",
        "D  Queries from Grafana",
        "E  Alerts (no external receiver is configured)",
    ))
    return pg
