"""GPU pre-sizing before any hardware exists: an analytic estimate with a range.

One replica spans ``n`` GPUs and holds one model:

* memory: the weights plus, for every sequence in flight, its KV cache and fixed
  state must fit in the usable share of ``n`` GPUs;
* prefill is limited by compute: 2 x active parameters FLOPs per prompt token, plus
  attention over the earlier tokens;
* a decode step is limited by memory bandwidth (the weights it reads plus every
  sequence's KV cache and state) or by compute, whichever is slower;
* the batch is the largest that fits and keeps the latency targets of the task.

These are not measurements. Prefix caching and speculative decoding are left out,
queueing is only covered by the headroom factor, and the efficiencies are
assumptions. Measure on the real GPU before buying at scale.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

from llmops.capacity import CapacityError, Slo, Task
from llmops.gpu_inputs import (
    Case,
    Efficiency,
    FailureDomain,
    Gpu,
    GpuPlan,
    ModelCard,
    Precision,
    Service,
)

REPLICA_SIZES = (1, 2, 4, 8, 16)
_KV_BYTES = {Precision.BF16: 2, Precision.FP8: 1}
GIGA = 1e9
TERA = 1e12


@dataclass(frozen=True)
class Setup:
    """The hardware choice one replica estimate is made for."""

    gpu: Gpu
    gpus: int
    precision: Precision
    kv_bytes: int
    efficiency: Efficiency

    @property
    def flops_per_s(self) -> float:
        return self.gpus * self.gpu.tflops(self.precision) * TERA * self.efficiency.compute

    @property
    def bytes_per_s(self) -> float:
        return self.gpus * self.gpu.bandwidth_tbs * TERA * self.efficiency.bandwidth


@dataclass(frozen=True)
class ReplicaEstimate:
    """What one replica does for one task."""

    batch: int
    requests_per_s: float
    ttft_s: float
    itl_s: float
    e2e_s: float
    breaches: tuple[str, ...]


def prefill_seconds(card: ModelCard, setup: Setup, prompt: int) -> float:
    """Time to read one prompt: the time to first token on an idle replica."""
    forward = 2 * card.active_params * prompt
    attention = 2 * card.query_dim * card.attention_layers * prompt**2
    return (forward + attention) / setup.flops_per_s


def step_seconds(card: ModelCard, setup: Setup, task: Task, batch: int) -> float:
    """Duration of one decode step, which adds one token to ``batch`` sequences."""
    context = task.prompt_tokens + task.output_tokens / 2
    kv_per_token = card.shape(setup.precision, setup.kv_bytes).kv_bytes_per_token
    # the linear-attention state is read and written at every step
    per_sequence = (
        context * kv_per_token + 2 * card.linear_state + card.window_bytes(setup.kv_bytes, context)
    )
    weights = card.weights_bytes(setup.precision) * card.read_share(batch)
    memory = (weights + batch * per_sequence) / setup.bytes_per_s
    attention = 4 * card.query_dim * card.attention_layers * context
    compute = batch * (2 * card.active_params + attention) / setup.flops_per_s
    return max(memory, compute)


def _largest_batch(step: Callable[[int], float], limit: int, budget: float) -> int:
    """The largest batch up to ``limit`` whose step fits ``budget``; 0 if none does."""
    low, high = 0, limit
    while low < high:
        middle = (low + high + 1) // 2
        if step(middle) <= budget:
            low = middle
        else:
            high = middle - 1
    return low


def _itl_budget(slo: Slo, ttft_s: float, output_tokens: int) -> float:
    budget = slo.itl_s if slo.itl_s is not None else math.inf
    if slo.e2e_s is not None and output_tokens > 1:
        budget = min(budget, (slo.e2e_s - ttft_s) / (output_tokens - 1))
    return budget


def _impossible(reason: str) -> ReplicaEstimate:
    return ReplicaEstimate(0, 0.0, math.inf, math.inf, math.inf, (reason,))


def estimate_replica(card: ModelCard, setup: Setup, task: Task, slo: Slo) -> ReplicaEstimate:
    """The batch, throughput and latencies of one replica serving one task."""
    length = task.prompt_tokens + task.output_tokens
    if length > card.max_context:
        return _impossible(f"{length} tokens exceed the model's context")
    memory = int(setup.gpus * setup.gpu.memory_gb * GIGA)
    fits = card.shape(setup.precision, setup.kv_bytes).max_sequences(memory, length)
    if fits < 1:
        return _impossible("does not fit in GPU memory")

    def step(batch: int) -> float:
        return step_seconds(card, setup, task, batch)

    ttft = prefill_seconds(card, setup, task.prompt_tokens)
    budget = _itl_budget(slo, ttft, task.output_tokens)
    batch = max(1, _largest_batch(step, fits, budget))
    itl = step(batch)
    e2e = ttft + (task.output_tokens - 1) * itl
    rate = 1 / (ttft + task.output_tokens * itl / batch)
    return ReplicaEstimate(batch, rate, ttft, itl, e2e, tuple(slo.misses(ttft, itl, e2e)))


@dataclass(frozen=True)
class TaskEstimate:
    task: Task
    peak_rate: float
    replica: ReplicaEstimate


@dataclass(frozen=True)
class ServiceEstimate:
    """Replica size and count one service needs for its load, before redundancy."""

    service: Service
    gpus_per_replica: int
    needed: int
    tasks: tuple[TaskEstimate, ...]

    @property
    def feasible(self) -> bool:
        return self.needed > 0


def _task_estimates(
    service: Service, card: ModelCard, setup: Setup, tasks: Mapping[str, Task], plan: GpuPlan
) -> tuple[TaskEstimate, ...]:
    rows = []
    for workload in service.workloads:
        if workload.task not in tasks:
            raise CapacityError(f"{service.name} refers to unknown task {workload.task!r}")
        task = tasks[workload.task]
        replica = estimate_replica(card, setup, task, task.slo_for(plan.tier))
        rows.append(TaskEstimate(task, workload.peak_rate(plan.burst), replica))
    return tuple(rows)


def size_service(
    service: Service, card: ModelCard, setup: Setup, tasks: Mapping[str, Task], plan: GpuPlan
) -> ServiceEstimate:
    """The replica size that carries the load on the fewest GPUs and meets every SLO."""
    options = []
    rows: tuple[TaskEstimate, ...] = ()
    sizes = [n for n in REPLICA_SIZES if n <= 2 * setup.gpu.gpus_per_node]
    for gpus in sizes:
        rows = _task_estimates(service, card, replace(setup, gpus=gpus), tasks, plan)
        if any(r.replica.breaches for r in rows):
            continue
        load = sum(r.peak_rate * plan.headroom / r.replica.requests_per_s for r in rows)
        needed = max(1, math.ceil(load - 1e-9))
        options.append(ServiceEstimate(service, gpus, needed, rows))
    if not options:
        return ServiceEstimate(service, sizes[-1], 0, rows)
    return min(options, key=lambda o: (o.needed * o.gpus_per_replica, o.gpus_per_replica))


@dataclass(frozen=True)
class Placement:
    """Replicas including redundancy, and the nodes that hold them."""

    nodes: int
    replicas: tuple[int, ...]
    gpus_used: int


def _surviving(needed: int, nodes: int) -> int:
    """Fewest replicas, at least two, that keep ``needed`` after losing one node."""
    count = max(2, needed + 1)
    while count - math.ceil(count / nodes) < needed:
        count += 1
    return count


def place(
    demands: Sequence[tuple[int, int]], gpus_per_node: int, domain: FailureDomain
) -> Placement:
    """Spread ``(replicas needed, GPUs per replica)`` demands over nodes with N+1."""
    own_nodes = [(n, g) for n, g in demands if g > gpus_per_node or domain is FailureDomain.REPLICA]
    if len(own_nodes) == len(demands):
        replicas = tuple(n + 1 for n, _ in demands)
        used = sum(r * g for r, (_, g) in zip(replicas, demands, strict=True))
        return Placement(max(1, math.ceil(used / gpus_per_node)), replicas, used)
    if own_nodes:
        raise CapacityError("services that span several nodes must be planned on their own")
    nodes = max(2, math.ceil(sum(n * g for n, g in demands) / gpus_per_node) + 1)
    while True:
        replicas = tuple(_surviving(n, nodes) for n, _ in demands)
        used = sum(r * g for r, (_, g) in zip(replicas, demands, strict=True))
        fits = all(
            math.ceil(r / nodes) * g <= gpus_per_node
            for r, (_, g) in zip(replicas, demands, strict=True)
        )
        if fits and used <= nodes * gpus_per_node:
            return Placement(nodes, replicas, used)
        nodes += 1


@dataclass(frozen=True)
class ClusterEstimate:
    """The whole plan on one GPU type under one efficiency case."""

    gpu: Gpu
    precision: Precision
    services: tuple[ServiceEstimate, ...]
    placement: Placement | None

    @property
    def gpus_bought(self) -> int:
        """GPUs come with their node, so whole nodes are bought."""
        return 0 if self.placement is None else self.placement.nodes * self.gpu.gpus_per_node


def estimate_cluster(
    plan: GpuPlan,
    gpu: Gpu,
    models: Mapping[str, ModelCard],
    tasks: Mapping[str, Task],
    case: Case,
) -> ClusterEstimate:
    """Size every service of ``plan`` on ``gpu``; no placement if one cannot meet its SLO."""
    precision = plan.precision if gpu.supports(plan.precision) else Precision.BF16
    if plan.kv_precision not in _KV_BYTES:
        raise CapacityError(f"kvPrecision must be bf16 or fp8, not {plan.kv_precision.value}")
    setup = Setup(gpu, 1, precision, _KV_BYTES[plan.kv_precision], plan.efficiency[case])
    sized = []
    for service in plan.services:
        if service.model not in models:
            raise CapacityError(f"{service.name} refers to unknown model {service.model!r}")
        sized.append(size_service(service, models[service.model], setup, tasks, plan))
    placement = None
    if all(s.feasible for s in sized):
        demands = [(s.needed, s.gpus_per_replica) for s in sized]
        placement = place(demands, gpu.gpus_per_node, plan.failure_domain)
    return ClusterEstimate(gpu, precision, tuple(sized), placement)
