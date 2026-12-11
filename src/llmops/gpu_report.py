"""`llmops capacity-estimate`: the GPU pre-sizing as a readable report."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from llmops.capacity import CapacityError, load_tasks
from llmops.catalog import Catalog
from llmops.gpu_inputs import (
    Case,
    GpuPlan,
    ModelCard,
    Precision,
    load_gpu_plan,
    load_gpus,
    load_models,
)
from llmops.gpu_sizing import ClusterEstimate, estimate_cluster

# bytes per streamed token through this platform's gateway, measured 2026-12-11
SSE_BYTES_PER_TOKEN = 276
# Llama 3 paper, 3.3.4: 419 unexpected interruptions, 58.7% GPU, 54 days, up to 16K GPUs
GPU_FAULTS_PER_GPU_DAY = 419 * 0.587 / (16_000 * 54)
LINK_GBITS = (25, 100)


def _task_lines(result: ClusterEstimate) -> list[str]:
    lines = [
        f"{'service':13}{'task':16}{'peak req/s':>10}{'GPUs':>5}{'batch':>6}{'TTFT ms':>8}"
        f"{'ITL ms':>7}{'E2E s':>7}{'req/s':>7}{'tok/s':>7}  per replica"
    ]
    for service in result.services:
        for row in service.tasks:
            r = row.replica
            head = f"{service.service.name:13}{row.task.name:16}{row.peak_rate:10.2f}"
            if r.breaches:
                lines.append(f"{head}  SLO not met: {'; '.join(r.breaches)}")
                continue
            lines.append(
                f"{head}{service.gpus_per_replica:5d}{r.batch:6d}{r.ttft_s * 1000:8.0f}"
                f"{r.itl_s * 1000:7.1f}{r.e2e_s:7.1f}{r.requests_per_s:7.2f}"
                f"{r.requests_per_s * row.task.output_tokens:7.0f}"
            )
    return lines


def _gpus_of(result: ClusterEstimate, index: int) -> str:
    if result.placement is None:
        return "SLO not met"
    return str(result.placement.replicas[index] * result.services[index].gpus_per_replica)


def _service_lines(cases: dict[Case, ClusterEstimate]) -> list[str]:
    typical = cases[Case.TYPICAL]
    assert typical.placement is not None
    lines = [
        f"{'service':13}{'model':20}{'for load':>9}{'deployed':>9}{'GPUs/rep':>9}{'GPUs':>6}"
        "  GPUs if efficiency is high..low"
    ]
    for i, s in enumerate(typical.services):
        lines.append(
            f"{s.service.name:13}{s.service.model:20}{s.needed:9d}"
            f"{typical.placement.replicas[i]:9d}{s.gpus_per_replica:9d}{_gpus_of(typical, i):>6}"
            f"  {_gpus_of(cases[Case.HIGH], i)}..{_gpus_of(cases[Case.LOW], i)}"
        )
    return lines


def _cluster_lines(
    plan: GpuPlan, result: ClusterEstimate, models: dict[str, ModelCard]
) -> list[str]:
    placement, gpu = result.placement, result.gpu
    assert placement is not None
    rows = [row for s in result.services for row in s.tasks]
    mbit = sum(r.peak_rate * r.task.output_tokens for r in rows) * SSE_BYTES_PER_TOKEN * 8 / 1e6
    kv_bytes = 2 if plan.kv_precision is Precision.BF16 else 1
    transfer = sum(
        row.peak_rate
        * row.task.prompt_tokens
        * models[s.service.model].shape(result.precision, kv_bytes).kv_bytes_per_token
        for s in result.services
        for row in s.tasks
    )
    power = (
        ""
        if gpu.tdp_watts is None
        else (f"; GPU power up to {result.gpus_bought * gpu.tdp_watts / 1000:.1f} kW (GPUs only)")
    )
    faults = result.gpus_bought * GPU_FAULTS_PER_GPU_DAY * 365
    lines = [
        f"Cluster: {placement.nodes} nodes x {gpu.gpus_per_node} GPUs = {result.gpus_bought} "
        f"GPUs to buy, {placement.gpus_used} running models{power}",
        f"Failures: about {faults:.1f} GPU-related interruptions a year (rate from Meta's Llama 3"
        " training run, a heavier load than serving)",
        f"Network: clients receive about {mbit:.0f} Mbit/s at peak; KV transfer if prefill and"
        f" decode were split: {transfer / 1e9:.2f} GB/s",
    ]
    for s in result.services:
        size = models[s.service.model].weights_bytes(result.precision)
        times = ", ".join(f"{size * 8 / (g * 1e9):.0f} s at {g} Gbit/s" for g in LINK_GBITS)
        lines.append(f"Cold start: {s.service.name} loads {size / 1e9:.0f} GB: {times}")
    return lines


def _compare(args: argparse.Namespace, plan: GpuPlan) -> list[str]:
    models, tasks = load_models(args.models), load_tasks(args.tasks)
    lines = [f"{'GPU':14}{'weights':>8}{'nodes':>6}{'bought':>7}{'running':>8}{'GPU kW':>7}"]
    for gpu in load_gpus(args.gpus).values():
        result = estimate_cluster(plan, gpu, models, tasks, Case.TYPICAL)
        head = f"{gpu.name:14}{result.precision.value:>8}"
        if result.placement is None:
            lines.append(f"{head}  SLO not met")
            continue
        power = "?" if gpu.tdp_watts is None else f"{result.gpus_bought * gpu.tdp_watts / 1000:.1f}"
        lines.append(
            f"{head}{result.placement.nodes:6d}{result.gpus_bought:7d}"
            f"{result.placement.gpus_used:8d}{power:>7}"
        )
    return lines


def _scaled(plan: GpuPlan, scale: float) -> GpuPlan:
    services = tuple(
        replace(s, workloads=tuple(replace(w, users=round(w.users * scale)) for w in s.workloads))
        for s in plan.services
    )
    return replace(plan, services=services)


def _detail(args: argparse.Namespace, plan: GpuPlan) -> list[str]:
    models, tasks = load_models(args.models), load_tasks(args.tasks)
    gpus = load_gpus(args.gpus)
    name = args.gpu or plan.gpu
    if name not in gpus:
        raise CapacityError(f"unknown GPU {name!r}; known: {', '.join(gpus)}")
    gpu = gpus[name]
    cases = {c: estimate_cluster(plan, gpu, models, tasks, c) for c in Case}
    typical = cases[Case.TYPICAL]
    lines = [
        f"GPU {gpu.name}, weights {typical.precision.value}, KV {plan.kv_precision.value}, "
        f"SLO {plan.tier.value}, survives losing one {plan.failure_domain.value}.",
        "An estimate, not a measurement.",
        "",
        *_task_lines(typical),
    ]
    if typical.placement is None:
        return lines
    return [*lines, "", *_service_lines(cases), "", *_cluster_lines(plan, typical, models)]


def _cmd_estimate(catalog: Catalog, args: argparse.Namespace) -> int:
    plan = load_gpu_plan(args.plan)
    if args.precision:
        plan = replace(plan, precision=Precision(args.precision))
    plan = _scaled(plan, args.scale)
    lines = _compare(args, plan) if args.compare else _detail(args, plan)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def register(add: Callable[[str, Any], argparse.ArgumentParser]) -> None:
    """Add the ``capacity-estimate`` subcommand."""
    command = add("capacity-estimate", _cmd_estimate)
    for name in ("plan", "gpus", "models", "tasks"):
        file = "gpu-plan.yaml" if name == "plan" else f"{name}.yaml"
        command.add_argument(f"--{name}", type=Path, default=Path("capacity") / file)
    command.add_argument("--gpu")
    command.add_argument("--precision", choices=[p.value for p in Precision])
    command.add_argument("--scale", type=float, default=1.0)
    command.add_argument("--compare", action="store_true")
