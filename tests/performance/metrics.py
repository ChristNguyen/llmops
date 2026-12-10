"""Pure latency and throughput calculations for the benchmark."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class RequestResult:
    ok: bool
    e2e: float
    ttft: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    gaps: tuple[float, ...] = ()
    error: str = ""

    @property
    def tpot(self) -> float | None:
        """Mean time per output token after the first."""
        if self.completion_tokens < 2:
            return None
        return (self.e2e - self.ttft) / (self.completion_tokens - 1)


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile; 0.0 for an empty sample."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def summarize(
    results: Sequence[RequestResult], wall: float, slo_ttft: float, slo_e2e: float
) -> dict[str, float]:
    good = [r for r in results if r.ok]
    gaps = [g for r in good for g in r.gaps]
    tpots = [t for r in good if (t := r.tpot) is not None]
    summary: dict[str, float] = {
        "requests": len(results),
        "errors": len(results) - len(good),
        "error_rate": (len(results) - len(good)) / len(results) if results else 0.0,
        "within_slo": sum(r.ttft <= slo_ttft and r.e2e <= slo_e2e for r in good),
        "wall_s": wall,
        "requests_per_s": len(good) / wall if wall else 0.0,
        "output_tokens_per_s": sum(r.completion_tokens for r in good) / wall if wall else 0.0,
        "input_tokens_per_s": sum(r.prompt_tokens for r in good) / wall if wall else 0.0,
        "tpot_mean_s": statistics.fmean(tpots) if tpots else 0.0,
        "itl_p50_s": percentile(gaps, 50),
        "itl_p95_s": percentile(gaps, 95),
        "output_tokens_mean": statistics.fmean(r.completion_tokens for r in good) if good else 0.0,
    }
    for p in (50, 95, 99):
        summary[f"ttft_p{p}_s"] = percentile([r.ttft for r in good], p)
        summary[f"e2e_p{p}_s"] = percentile([r.e2e for r in good], p)
    return summary
