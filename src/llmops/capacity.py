"""Capacity planning: replicas and memory from usage, task shapes, SLOs and measurements.

The method follows llm-d-planner: measure each model under the token shape of a
task, keep the highest request rate whose p95 latencies meet the task's SLO (the
goodput of one replica), then

    replicas = ceil(sum over its tasks of peak rate x headroom / goodput) + spare

Memory per replica is weights plus, for every concurrent sequence, the KV cache of
its context and, for hybrid models, the fixed state of the linear-attention layers.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, BinaryIO

import yaml

SECONDS_PER_HOUR = 3600
GIB = 1 << 30


class CapacityError(ValueError):
    """An input file is missing, malformed or inconsistent."""


class SloTier(Enum):
    """Production targets for datacenter GPUs, or relaxed targets for this laptop."""

    PRODUCTION = "production"
    DEMO = "demo"


@dataclass(frozen=True)
class Slo:
    """p95 latency targets; ``None`` means the task has no such target."""

    ttft_s: float | None = None
    itl_s: float | None = None
    e2e_s: float | None = None

    def breaches(self, m: Measurement) -> list[str]:
        """The targets that ``m`` misses, as readable strings."""
        return self.misses(m.ttft_p95_s, m.itl_p95_s, m.e2e_p95_s)

    def misses(self, ttft_s: float, itl_s: float, e2e_s: float) -> list[str]:
        """The targets that these latencies exceed, as readable strings."""
        checks = (
            ("TTFT", self.ttft_s, ttft_s),
            ("ITL", self.itl_s, itl_s),
            ("E2E", self.e2e_s, e2e_s),
        )
        return [
            f"{name} {actual:.3g}s > {target:g}s"
            for name, target, actual in checks
            if target is not None and actual > target
        ]


@dataclass(frozen=True)
class Task:
    """A kind of request: its token shape and latency targets."""

    name: str
    prompt_tokens: int
    output_tokens: int
    slos: Mapping[SloTier, Slo]
    source: str = ""

    def slo_for(self, tier: SloTier) -> Slo:
        if tier not in self.slos:
            raise CapacityError(f"task {self.name!r} has no {tier.value} SLO")
        return self.slos[tier]


@dataclass(frozen=True)
class Workload:
    """Who sends which task to which model alias, in the peak hour."""

    task: str
    model: str
    users: int
    requests_per_user_hour: float

    def peak_rate(self, burst: float) -> float:
        """Requests per second in the busiest minute of the peak hour."""
        return self.users * self.requests_per_user_hour / SECONDS_PER_HOUR * burst


@dataclass(frozen=True)
class Measurement:
    """One concurrency level of a task-shaped benchmark on one model alias."""

    model: str
    task: str
    concurrency: int
    requests_per_s: float
    ttft_p95_s: float
    itl_p95_s: float
    e2e_p95_s: float
    error_rate: float
    prompt_tokens_mean: float = 0.0
    output_tokens_mean: float = 0.0


def goodput(measurements: Iterable[Measurement], slo: Slo) -> Measurement | None:
    """The level with the most requests per second that meets every target without errors."""
    passing = [m for m in measurements if m.error_rate == 0 and not slo.breaches(m)]
    return max(passing, key=lambda m: m.requests_per_s, default=None)


def replicas(load: float, spare: int) -> int:
    """Whole replicas for ``load`` replicas' worth of work, plus ``spare`` ones."""
    return max(1, math.ceil(load - 1e-9)) + spare


@dataclass(frozen=True)
class PlanLine:
    """What one workload asks of its model."""

    workload: Workload
    task: Task
    peak_rate: float
    best: Measurement | None
    load: float
    """Replicas' worth of work including headroom; 0 when the SLO cannot be met."""
    reason: str


@dataclass(frozen=True)
class ModelPlan:
    """The deployment of one model alias, which serves all of its workloads."""

    model: str
    lines: tuple[PlanLine, ...]
    replicas: int | None
    """``None`` when one of the workloads cannot meet its SLO."""


def _plan_line(
    w: Workload,
    tasks: Mapping[str, Task],
    measurements: Sequence[Measurement],
    tier: SloTier,
    burst: float,
    headroom: float,
) -> PlanLine:
    if w.task not in tasks:
        raise CapacityError(f"workload refers to unknown task {w.task!r}")
    task = tasks[w.task]
    slo = task.slo_for(tier)
    levels = [m for m in measurements if m.model == w.model and m.task == w.task]
    rate = w.peak_rate(burst)
    best = goodput(levels, slo)
    if best is None:
        return PlanLine(w, task, rate, None, 0.0, _why_not(levels, slo))
    if best.requests_per_s <= 0:
        raise CapacityError(f"{w.model} {w.task}: a replica must serve a positive request rate")
    return PlanLine(w, task, rate, best, rate * headroom / best.requests_per_s, "")


def plan(
    workloads: Sequence[Workload],
    tasks: Mapping[str, Task],
    measurements: Sequence[Measurement],
    tier: SloTier,
    burst: float = 1.5,
    headroom: float = 1.2,
    spare: int = 1,
) -> list[ModelPlan]:
    """Replicas per model; a model with a workload no level served gets ``None``."""
    lines: dict[str, list[PlanLine]] = {}
    for w in workloads:
        line = _plan_line(w, tasks, measurements, tier, burst, headroom)
        lines.setdefault(w.model, []).append(line)
    result = []
    for model, rows in lines.items():
        sized = all(row.best is not None for row in rows)
        count = replicas(sum(row.load for row in rows), spare) if sized else None
        result.append(ModelPlan(model, tuple(rows), count))
    return result


def _why_not(levels: Sequence[Measurement], slo: Slo) -> str:
    if not levels:
        return "not measured"
    lightest = min(levels, key=lambda m: m.concurrency)
    if lightest.error_rate:
        return f"errors at concurrency {lightest.concurrency}"
    return "even one request at a time: " + "; ".join(slo.breaches(lightest))


@dataclass(frozen=True)
class ModelShape:
    """What a model keeps in memory per token and per sequence."""

    attention_layers: int
    kv_heads: int
    key_dim: int
    value_dim: int
    kv_element_bytes: int
    state_bytes_per_sequence: int
    weights_bytes: int

    @property
    def kv_bytes_per_token(self) -> int:
        """Keys and values of one token across the layers that keep a KV cache."""
        per_layer = self.kv_heads * (self.key_dim + self.value_dim) * self.kv_element_bytes
        return self.attention_layers * per_layer

    def memory_bytes(self, sequences: int, context: int) -> int:
        """Weights plus the cache of ``sequences`` concurrent sequences of ``context`` tokens."""
        per_sequence = context * self.kv_bytes_per_token + self.state_bytes_per_sequence
        return self.weights_bytes + sequences * per_sequence

    def max_sequences(self, memory_bytes: int, context: int, overhead: float = 0.15) -> int:
        """Concurrent sequences that fit, keeping ``overhead`` of memory for activations."""
        free = memory_bytes * (1 - overhead) - self.weights_bytes
        per_sequence = context * self.kv_bytes_per_token + self.state_bytes_per_sequence
        return max(0, int(free // per_sequence))


def linear_state_bytes(
    layers: int, key_heads: int, value_heads: int, key_dim: int, value_dim: int, conv: int
) -> int:
    """Gated DeltaNet state of one sequence, in float32 as both runtimes keep it."""
    recurrent = value_heads * key_dim * value_dim
    convolution = (conv - 1) * (2 * key_heads * key_dim + value_heads * value_dim)
    return layers * (recurrent + convolution) * 4


def shape_from_hf_config(model_dir: Path, kv_element_bytes: int = 2) -> ModelShape:
    """Shape of a Hugging Face or MLX model directory (``config.json`` plus weights)."""
    try:
        raw = json.loads(next(model_dir.rglob("config.json")).read_text(encoding="utf-8"))
    except (StopIteration, OSError, json.JSONDecodeError) as exc:
        raise CapacityError(f"no readable config.json under {model_dir}") from exc
    c: dict[str, Any] = raw.get("text_config", raw)
    layers = int(c["num_hidden_layers"])
    interval = int(c.get("full_attention_interval", 1))
    attention = layers // interval
    head_dim = int(c.get("head_dim") or c["hidden_size"] // c["num_attention_heads"])
    state = 0
    if interval > 1:
        state = linear_state_bytes(
            layers - attention, int(c["linear_num_key_heads"]), int(c["linear_num_value_heads"]),
            int(c["linear_key_head_dim"]), int(c["linear_value_head_dim"]),
            int(c["linear_conv_kernel_dim"]),
        )  # fmt: skip
    weights = sum(p.stat().st_size for p in model_dir.rglob("*.safetensors"))
    return ModelShape(
        attention, int(c["num_key_value_heads"]), head_dim, head_dim, kv_element_bytes, state,
        weights,
    )  # fmt: skip


_GGUF_SCALARS = {
    0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
    10: "<Q", 11: "<q", 12: "<d",
}  # fmt: skip
_GGUF_STRING, _GGUF_ARRAY = 8, 9


def _gguf_read(stream: BinaryIO, fmt: str) -> Any:
    return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))[0]


def _gguf_value(stream: BinaryIO, kind: int) -> Any:
    if kind == _GGUF_STRING:
        return stream.read(_gguf_read(stream, "<Q")).decode("utf-8", "replace")
    if kind == _GGUF_ARRAY:
        item, count = _gguf_read(stream, "<I"), _gguf_read(stream, "<Q")
        return [_gguf_value(stream, item) for _ in range(count)]
    return _gguf_read(stream, _GGUF_SCALARS[kind])


def gguf_metadata(path: Path) -> dict[str, Any]:
    """The key/value header of a GGUF file (tensor data is not read)."""
    try:
        with path.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                raise CapacityError(f"{path} is not a GGUF file")
            _gguf_read(stream, "<I")  # version
            _gguf_read(stream, "<Q")  # tensor count
            count = _gguf_read(stream, "<Q")
            result = {}
            for _ in range(count):
                key = stream.read(_gguf_read(stream, "<Q")).decode("utf-8")
                result[key] = _gguf_value(stream, _gguf_read(stream, "<I"))
            return result
    except (OSError, struct.error, KeyError) as exc:
        raise CapacityError(f"cannot read GGUF metadata of {path}: {exc}") from exc


def shape_from_gguf(path: Path, kv_element_bytes: int = 2) -> ModelShape:
    """Shape of a GGUF model (llama.cpp keeps the KV cache in f16 by default)."""
    meta = gguf_metadata(path)
    arch = meta["general.architecture"]

    def get(key: str, default: Any = None) -> Any:
        return meta.get(f"{arch}.{key}", default)

    layers = int(get("block_count"))
    interval = int(get("full_attention_interval", 1))
    attention = layers // interval
    state = 0
    if interval > 1:
        groups, value_heads = int(get("ssm.group_count")), int(get("ssm.time_step_rank"))
        state_size = int(get("ssm.state_size"))
        value_dim = int(get("ssm.inner_size")) // value_heads
        state = linear_state_bytes(
            layers - attention, groups, value_heads, state_size, value_dim,
            int(get("ssm.conv_kernel")),
        )  # fmt: skip
    return ModelShape(
        attention, int(get("attention.head_count_kv")), int(get("attention.key_length")),
        int(get("attention.value_length")), kv_element_bytes, state, path.stat().st_size,
    )  # fmt: skip


def _slo(raw: Mapping[str, Any] | None) -> Slo:
    raw = raw or {}
    if unknown := set(raw) - {"ttft", "itl", "e2e"}:
        raise CapacityError(f"unknown SLO keys: {sorted(unknown)}")
    return Slo(*(float(raw[k]) if raw.get(k) is not None else None for k in ("ttft", "itl", "e2e")))


def load_tasks(path: Path) -> dict[str, Task]:
    """Task shapes and SLOs from ``capacity/tasks.yaml``."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]
        return {
            t["name"]: Task(
                t["name"],
                int(t["promptTokens"]),
                int(t["outputTokens"]),
                {SloTier(tier): _slo(v) for tier, v in t["slo"].items()},
                str(t.get("source", "")),
            )  # fmt: skip
            for t in raw
        }
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise CapacityError(f"invalid task file {path}: {exc}") from exc


def load_usage(path: Path) -> tuple[list[Workload], dict[str, float]]:
    """Workloads and planning factors (burst, headroom, spare) from a usage file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        workloads = [
            Workload(w["task"], w["model"], int(w["users"]), float(w["requestsPerUserHour"]))
            for w in raw["workloads"]
        ]
        factors = {k: float(v) for k, v in (raw.get("factors") or {}).items()}
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise CapacityError(f"invalid usage file {path}: {exc}") from exc
    if unknown := set(factors) - {"burst", "headroom", "spare"}:
        raise CapacityError(f"unknown factors in {path}: {sorted(unknown)}")
    return workloads, factors


def load_measurements(path: Path) -> list[Measurement]:
    """Rows written by ``tests/performance/capacity_bench.py``."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["measurements"]
        return [Measurement(**row) for row in rows]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise CapacityError(f"invalid measurement file {path}: {exc}") from exc
