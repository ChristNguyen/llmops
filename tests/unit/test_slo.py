"""SLO rule generation: committed files, wiring between rules, input validation."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from llmops.capacity import SloTier, load_tasks, load_usage
from llmops.slo import SloError, load_objectives, prometheus_rule, rendered

ROOT = Path(__file__).resolve().parents[2]
OBJECTIVES = load_objectives(ROOT / "platform" / "observability" / "slo" / "objectives.yaml")


def test_the_committed_files_are_up_to_date() -> None:
    for path, content in rendered(ROOT).items():
        assert path.read_text("utf-8") == content, f"run 'make render': {path.name}"


def test_every_series_a_rule_reads_is_recorded_before_it() -> None:
    recorded: set[str] = set()
    for group in prometheus_rule(OBJECTIVES)["spec"]["groups"]:
        for rule in group["rules"]:
            used = set(re.findall(r"llmops:[a-z0-9_]+:[a-z0-9_]+", rule["expr"]))
            assert used <= recorded, rule
            recorded |= {rule["record"]} if "record" in rule else set()


def test_gateway_thresholds_are_the_loosest_targets_of_the_planned_tasks() -> None:
    tasks = load_tasks(ROOT / "capacity" / "tasks.yaml")
    workloads, _ = load_usage(ROOT / "capacity" / "usage.yaml")
    demo = [tasks[w.task].slo_for(SloTier.DEMO) for w in workloads]
    thresholds = {o.name: o.threshold_seconds for o in OBJECTIVES}

    assert thresholds["ttft"] == max(slo.ttft_s for slo in demo if slo.ttft_s is not None)
    assert thresholds["e2e"] == max(slo.e2e_s for slo in demo if slo.e2e_s is not None)


def test_alert_limits_follow_the_error_budget() -> None:
    rules = prometheus_rule(OBJECTIVES)["spec"]["groups"][0]["rules"]
    limits = {r["alert"]: r["expr"] for r in rules if "alert" in r}

    # availability 99.5%: 14.4 and 6 times the 0.5% budget
    assert "> 0.072 and" in limits["SloAvailabilityFastBurn"]
    assert "> 0.03 and" in limits["SloAvailabilitySlowBurn"]


@pytest.mark.parametrize(
    ("objective", "message"),
    [
        ("{name: a, kind: availability, target: 99.5}", "between 0 and 1"),
        ("{name: a-b, kind: availability, target: 0.9}", "lower case"),
        ("{name: a, kind: latency, target: 0.9, metric: m, thresholdSeconds: 3}", "bucket"),
        ("{name: a, kind: uptime, target: 0.9}", "uptime"),
        ("{kind: availability, target: 0.9}", "name"),
    ],
)
def test_invalid_objectives_are_rejected(tmp_path: Path, objective: str, message: str) -> None:
    (tmp_path / "o.yaml").write_text(f"objectives: [{objective}]")
    with pytest.raises(SloError, match=message):
        load_objectives(tmp_path / "o.yaml")


def test_duplicate_names_are_rejected(tmp_path: Path) -> None:
    one = "{name: a, kind: availability, target: 0.9}"
    (tmp_path / "o.yaml").write_text(f"objectives: [{one}, {one}]")
    with pytest.raises(SloError, match="unique"):
        load_objectives(tmp_path / "o.yaml")
