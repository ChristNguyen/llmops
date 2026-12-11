"""SLO recording rules, burn-rate alerts and dashboard, generated from objectives.

The service level indicators are measured at the gateway, per model alias. Alerts
follow the multiwindow burn-rate method of the Google SRE workbook: they fire when
the error budget is being spent many times faster than the objective allows, over
a long window (it matters) and a short one (it is still happening).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

# bucket boundaries of LiteLLM's latency histograms; other thresholds match no series
LATENCY_BUCKETS = (
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0,
    420.0, 600.0,
)  # fmt: skip
SERVING_ROUTES = "/(v1/)?(chat/completions|completions|embeddings|rerank)"
# requests the long window needs before its ratio means anything
MIN_REQUESTS = 10


class SloError(ValueError):
    """The objectives file is invalid."""


class SliKind(Enum):
    AVAILABILITY = "availability"
    LATENCY = "latency"


@dataclass(frozen=True)
class Objective:
    """A share of requests that must be good."""

    name: str
    kind: SliKind
    target: float
    metric: str = ""
    threshold_seconds: float = 0.0

    @property
    def budget(self) -> float:
        """The share of requests that may be bad."""
        return round(1 - self.target, 6)

    def record(self, suffix: str) -> str:
        return f"llmops:slo_{self.name}_{suffix}"


@dataclass(frozen=True)
class BurnAlert:
    speed: str
    severity: str
    factor: float
    long_window: str
    long_seconds: int
    short_window: str


BURN_ALERTS = (
    BurnAlert("Fast", "critical", 14.4, "1h", 3600, "5m"),
    BurnAlert("Slow", "warning", 6, "6h", 21600, "30m"),
)
WINDOWS = tuple(w for a in BURN_ALERTS for w in (a.short_window, a.long_window))


def _objective(raw: dict[str, Any]) -> Objective:
    item = Objective(
        raw["name"], SliKind(raw["kind"]), float(raw["target"]), raw.get("metric", ""),
        float(raw.get("thresholdSeconds", 0)),
    )  # fmt: skip
    if not re.fullmatch(r"[a-z][a-z0-9_]*", item.name):
        raise SloError(f"objective name {item.name!r} must be lower case letters and digits")
    if not 0 < item.target < 1:
        raise SloError(f"{item.name}: target must be between 0 and 1")
    if item.kind is SliKind.LATENCY and (
        not item.metric or item.threshold_seconds not in LATENCY_BUCKETS
    ):
        raise SloError(f"{item.name}: needs a metric and a threshold that is a histogram bucket")
    return item


def load_objectives(path: Path) -> list[Objective]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        objectives = [_objective(o) for o in raw["objectives"]]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        raise SloError(f"invalid objectives file {path}: {exc!r}") from exc
    except ValueError as exc:
        raise SloError(f"invalid objectives file {path}: {exc}") from exc
    if len({o.name for o in objectives}) != len(objectives):
        raise SloError(f"{path}: objective names must be unique")
    return objectives


def _by_alias(selector: str, window: str) -> str:
    """Request rate per alias; a direct deployment call counts for its alias."""
    return (
        f'sum by (alias) (label_replace(rate({selector}[{window}]), "alias", "$1", '
        f'"requested_model", "([^:]+).*"))'
    )


def _rule(record: str, expr: str) -> dict[str, str]:
    return {"record": record, "expr": expr}


def _availability_rules(o: Objective, window: str) -> list[dict[str, str]]:
    failed = (
        'litellm_proxy_failed_requests_metric_total{exception_status=~"5..|408|None",'
        f'route=~"{SERVING_ROUTES}",requested_model!~"|None"}}'
    )
    errors, success, requests = (
        o.record(f"{kind}:rate{window}") for kind in ("errors", "success", "requests")
    )
    both = f'{{__name__=~"{errors}|{success}"}}'
    return [
        _rule(errors, _by_alias(failed, window)),
        _rule(success, _by_alias("litellm_deployment_success_responses_total", window)),
        _rule(requests, f"sum by (alias) ({both})"),
        _rule(o.record(f"error:ratio_rate{window}"), f"({errors} or {requests} * 0) / {requests}"),
    ]


def _latency_rules(o: Objective, window: str) -> list[dict[str, str]]:
    requests = o.record(f"requests:rate{window}")
    within = _by_alias(f'{o.metric}_bucket{{le="{o.threshold_seconds}"}}', window)
    return [
        _rule(requests, _by_alias(f"{o.metric}_count", window)),
        _rule(o.record(f"error:ratio_rate{window}"), f"1 - {within} / {requests}"),
    ]


def _alert(o: Objective, alert: BurnAlert) -> dict[str, Any]:
    limit = f"{alert.factor * o.budget:g}"
    ratio = o.record("error:ratio_rate")
    volume = o.record(f"requests:rate{alert.long_window}")
    expr = (
        f"{ratio}{alert.long_window} > {limit} and {ratio}{alert.short_window} > {limit} "
        f"and {volume} * {alert.long_seconds} > {MIN_REQUESTS}"
    )
    summary = (
        f"{{{{ $labels.alias }}}}: the {o.name} error budget burns more than "
        f"{alert.factor:g} times too fast"
    )
    return {
        "alert": f"Slo{o.name.title().replace('_', '')}{alert.speed}Burn",
        "expr": expr,
        "labels": {"severity": alert.severity, "slo": o.name},
        "annotations": {"summary": summary},
    }


def prometheus_rule(objectives: Iterable[Objective]) -> dict[str, Any]:
    """The ``PrometheusRule`` object."""
    builders = {SliKind.AVAILABILITY: _availability_rules, SliKind.LATENCY: _latency_rules}
    groups = []
    for o in objectives:
        rules = [r for window in WINDOWS for r in builders[o.kind](o, window)]
        rules += [_alert(o, alert) for alert in BURN_ALERTS]
        groups.append({"name": f"llmops.slo.{o.name}", "rules": rules})
    # llama.cpp only exposes totals, so this is a mean and not a percentile
    seconds, tokens = (
        f"sum by (job, llmops_io_deployment) (rate(llamacpp:{name}[5m]))"
        for name in ("tokens_predicted_seconds_total", "tokens_predicted_total")
    )
    itl = _rule("llmops:llamacpp_itl_seconds:mean5m", f"{seconds} / {tokens}")
    groups.append({"name": "llmops.slo.itl", "rules": [itl]})
    return {
        "apiVersion": "monitoring.coreos.com/v1",
        "kind": "PrometheusRule",
        "metadata": {"name": "llmops-slo", "namespace": "observability"},
        "spec": {"groups": groups},
    }


def _panel(number: int, title: str, expr: str, legend: str, unit: str) -> dict[str, Any]:
    source = {"type": "prometheus", "uid": "prometheus"}
    return {
        "id": number,
        "title": title,
        "type": "timeseries",
        "datasource": source,
        "gridPos": {"h": 8, "w": 12, "x": 12 * ((number - 1) % 2), "y": 8 * ((number - 1) // 2)},
        "fieldConfig": {"defaults": {"min": 0, "unit": unit}, "overrides": []},
        "targets": [{"datasource": source, "expr": expr, "legendFormat": legend, "refId": "A"}],
    }


def dashboard(objectives: Iterable[Objective]) -> dict[str, Any]:
    """Error ratio and budget burn rate of every objective, plus llama.cpp ITL."""
    panels: list[dict[str, Any]] = []
    for o in objectives:
        limit = f" (over {o.threshold_seconds:g} s)" if o.kind is SliKind.LATENCY else ""
        title = f"{o.name}: bad requests{limit}, budget {o.budget:.1%}"
        ratio = o.record("error:ratio_rate5m")
        panels.append(_panel(len(panels) + 1, title, ratio, "{{alias}}", "percentunit"))
        burn = f"{o.record('error:ratio_rate1h')} / {o.budget:g}"
        title = f"{o.name}: burn rate over 1 h (1 = on budget)"
        panels.append(_panel(len(panels) + 1, title, burn, "{{alias}}", "none"))
    panels.append(
        _panel(
            len(panels) + 1,
            "Time per output token, llama.cpp mean",
            "llmops:llamacpp_itl_seconds:mean5m",
            "{{llmops_io_deployment}}",
            "s",
        )  # fmt: skip
    )
    return {
        "uid": "llmops-slo",
        "title": "Service level objectives",
        "tags": ["llmops"],
        "schemaVersion": 39,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "panels": panels,
    }


def rendered(root: Path) -> dict[Path, str]:
    """The generated files, by path, for the objectives under ``root``."""
    observability = root / "platform" / "observability"
    objectives = load_objectives(observability / "slo" / "objectives.yaml")
    header = "# Generated by `make render` from objectives.yaml. Do not edit.\n"
    rules = yaml.safe_dump(prometheus_rule(objectives), sort_keys=False, width=100)
    board = json.dumps(dashboard(objectives), indent=1) + "\n"
    return {
        observability / "slo" / "slo.yaml": header + rules,
        observability / "monitoring" / "dashboards" / "llmops-slo.json": board,
    }
