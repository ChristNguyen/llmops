"""Cost per million output tokens from measured throughput and a machine's hourly price.

The throughput is measured by the benchmark; the hourly price is an input that
the reader supplies (cloud rate, or amortised hardware plus power). A busy share
below 1.0 accounts for idle time, which usually dominates the real bill.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class CostError(ValueError):
    """The benchmark file or the pricing inputs cannot give a cost."""


@dataclass(frozen=True)
class Throughput:
    target: str
    scenario: str
    concurrency: int
    output_tokens_per_s: float


@dataclass(frozen=True)
class Cost:
    throughput: Throughput
    hourly_price: float
    busy_share: float

    @property
    def per_million_output_tokens(self) -> float:
        tokens_per_hour = self.throughput.output_tokens_per_s * 3600 * self.busy_share
        return self.hourly_price / tokens_per_hour * 1_000_000


def peak_throughput(rows: Sequence[Mapping[str, Any]]) -> dict[str, Throughput]:
    """The highest error-free aggregate output rate of each benchmark target."""
    best: dict[str, Throughput] = {}
    for row in rows:
        if row["errors"]:
            continue
        found = Throughput(
            row["target"], row["scenario"], row["concurrency"], row["output_tokens_per_s"]
        )
        current = best.get(found.target)
        if current is None or found.output_tokens_per_s > current.output_tokens_per_s:
            best[found.target] = found
    return best


def costs(results: Path, hourly_price: float, busy_share: float = 1.0) -> list[Cost]:
    """Cost of every target in a ``results-*.json`` benchmark file."""
    if hourly_price <= 0 or not 0 < busy_share <= 1:
        raise CostError("hourly price must be positive and busy share in (0, 1]")
    try:
        rows = json.loads(results.read_text(encoding="utf-8"))["rows"]
        peaks = peak_throughput(rows)
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise CostError(f"cannot read benchmark results {results}: {exc}") from exc
    return [Cost(peaks[name], hourly_price, busy_share) for name in sorted(peaks)]
