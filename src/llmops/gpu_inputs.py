"""Inputs of the GPU pre-sizing: datasheet figures, model cards and the plan file."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

from llmops.capacity import CapacityError, ModelShape, SloTier, Workload, linear_state_bytes


class Precision(Enum):
    """Storage of the weights or of the KV cache."""

    BF16 = "bf16"
    FP8 = "fp8"
    INT4 = "int4"
    PUBLISHED = "published"


_BYTES_PER_VALUE = {Precision.BF16: 2.0, Precision.FP8: 1.0, Precision.INT4: 0.5}


class FailureDomain(Enum):
    """What the deployment must survive without dropping below the planned load."""

    NODE = "node"
    REPLICA = "replica"


class Case(Enum):
    """Which efficiency assumption an estimate uses."""

    LOW = "low"
    TYPICAL = "typical"
    HIGH = "high"


@dataclass(frozen=True)
class Gpu:
    """Datasheet figures of one GPU; TFLOPS are dense."""

    name: str
    memory_gb: float
    bandwidth_tbs: float
    bf16_tflops: float
    fp8_tflops: float | None
    tdp_watts: float | None
    gpus_per_node: int

    def supports(self, precision: Precision) -> bool:
        return precision is not Precision.FP8 or self.fp8_tflops is not None

    def tflops(self, precision: Precision) -> float:
        """TFLOPS for weights of this precision; INT4 and MXFP4 compute in BF16."""
        if precision is not Precision.FP8:
            return self.bf16_tflops
        if self.fp8_tflops is None:
            raise CapacityError(f"{self.name} has no FP8 tensor cores")
        return self.fp8_tflops


@dataclass(frozen=True)
class ModelCard:
    """What the estimate needs to know about a model."""

    name: str
    params: float
    active_params: float
    published_bytes: int
    attention_layers: int
    kv_heads: int
    head_dim: int
    query_dim: int
    max_context: int
    linear_state: int = 0
    """Bytes of the linear-attention state of one sequence (hybrid models)."""
    sliding_layers: int = 0
    sliding_window: int = 0
    experts: int = 0
    experts_per_token: int = 0

    def weights_bytes(self, precision: Precision) -> int:
        if precision is Precision.PUBLISHED:
            return self.published_bytes
        return int(self.params * _BYTES_PER_VALUE[precision])

    def window_bytes(self, kv_bytes: int, context: float) -> float:
        """KV cache of the sliding-window layers for one sequence of ``context`` tokens."""
        per_token = self.kv_heads * 2 * self.head_dim * kv_bytes
        return self.sliding_layers * min(self.sliding_window, context) * per_token

    def shape(self, precision: Precision, kv_bytes: int) -> ModelShape:
        """Memory shape; the sliding window and linear state are fixed per sequence."""
        fixed = self.linear_state + int(self.window_bytes(kv_bytes, self.sliding_window))
        return ModelShape(
            self.attention_layers, self.kv_heads, self.head_dim, self.head_dim, kv_bytes,
            fixed, self.weights_bytes(precision),
        )  # fmt: skip

    def read_share(self, batch: int) -> float:
        """Share of the weights one decode step reads: all of them unless the model is MoE.

        A MoE step reads every expert that any sequence of the batch picked, which
        tends to the whole model as the batch grows.
        """
        if not self.experts:
            return 1.0
        missed = (1 - self.experts_per_token / self.experts) ** max(0, batch - 1)
        return 1 - (1 - self.active_params / self.params) * missed


@dataclass(frozen=True)
class Efficiency:
    """Share of the datasheet compute and memory bandwidth actually reached."""

    compute: float
    bandwidth: float


@dataclass(frozen=True)
class Service:
    """One alias to deploy: its model and the load it receives."""

    name: str
    model: str
    workloads: tuple[Workload, ...]


@dataclass(frozen=True)
class GpuPlan:
    """The ``capacity/gpu-plan.yaml`` file."""

    gpu: str
    precision: Precision
    kv_precision: Precision
    tier: SloTier
    failure_domain: FailureDomain
    burst: float
    headroom: float
    efficiency: Mapping[Case, Efficiency]
    services: tuple[Service, ...]


def _read(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CapacityError(f"cannot read {path}: {exc}") from exc


def _gpu(raw: Mapping[str, Any]) -> Gpu:
    fp8, tdp = raw["fp8Tflops"], raw["tdpWatts"]
    return Gpu(
        raw["name"], float(raw["memoryGB"]), float(raw["bandwidthTBs"]), float(raw["bf16Tflops"]),
        None if fp8 is None else float(fp8), None if tdp is None else float(tdp),
        int(raw["gpusPerNode"]),
    )  # fmt: skip


def load_gpus(path: Path) -> dict[str, Gpu]:
    try:
        return {g.name: g for g in map(_gpu, _read(path)["gpus"])}
    except (KeyError, TypeError, ValueError) as exc:
        raise CapacityError(f"invalid GPU file {path}: {exc!r}") from exc


def _model(raw: Mapping[str, Any]) -> ModelCard:
    linear = raw.get("linearAttention")
    state = 0
    if linear:
        state = linear_state_bytes(
            linear["layers"], linear["keyHeads"], linear["valueHeads"], linear["keyDim"],
            linear["valueDim"], linear["conv"],
        )  # fmt: skip
    return ModelCard(
        raw["name"], float(raw["params"]), float(raw["activeParams"]), int(raw["publishedBytes"]),
        int(raw["attentionLayers"]), int(raw["kvHeads"]), int(raw["headDim"]),
        int(raw["queryDim"]), int(raw["maxContext"]), state, int(raw.get("slidingLayers", 0)),
        int(raw.get("slidingWindow", 0)), int(raw.get("experts", 0)),
        int(raw.get("expertsPerToken", 0)),
    )  # fmt: skip


def load_models(path: Path) -> dict[str, ModelCard]:
    try:
        return {m.name: m for m in map(_model, _read(path)["models"])}
    except (KeyError, TypeError, ValueError) as exc:
        raise CapacityError(f"invalid model file {path}: {exc!r}") from exc


def _service(raw: Mapping[str, Any]) -> Service:
    workloads = tuple(
        Workload(w["task"], raw["name"], int(w["users"]), float(w["requestsPerUserHour"]))
        for w in raw["workloads"]
    )
    return Service(raw["name"], raw["model"], workloads)


def load_gpu_plan(path: Path) -> GpuPlan:
    raw = _read(path)
    try:
        return GpuPlan(
            raw["gpu"], Precision(raw["precision"]), Precision(raw["kvPrecision"]),
            SloTier(raw["tier"]), FailureDomain(raw["failureDomain"]),
            float(raw["factors"]["burst"]), float(raw["factors"]["headroom"]),
            {c: Efficiency(**raw["efficiency"][c.value]) for c in Case},
            tuple(_service(s) for s in raw["services"]),
        )  # fmt: skip
    except (KeyError, TypeError, ValueError) as exc:
        raise CapacityError(f"invalid GPU plan {path}: {exc!r}") from exc
