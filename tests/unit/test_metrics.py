from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "performance"))

from metrics import RequestResult, percentile, summarize  # noqa: E402


def test_percentile_uses_nearest_rank() -> None:
    values = [float(v) for v in range(1, 101)]
    assert (percentile(values, 50), percentile(values, 95), percentile(values, 99)) == (50, 95, 99)
    assert percentile([], 50) == 0.0


def test_tpot_excludes_the_first_token() -> None:
    assert RequestResult(True, e2e=3.0, ttft=1.0, completion_tokens=11).tpot == 0.2
    assert RequestResult(True, e2e=1.0, completion_tokens=1).tpot is None


def test_failed_requests_count_as_errors_not_latency() -> None:
    results = [
        RequestResult(True, e2e=2.0, ttft=1.0, completion_tokens=3),
        RequestResult(False, 9.0),
    ]
    summary = summarize(results, wall=2.0, slo_ttft=5, slo_e2e=60)
    assert summary["error_rate"] == 0.5
    assert summary["e2e_p99_s"] == 2.0
    assert summary["output_tokens_per_s"] == 1.5
