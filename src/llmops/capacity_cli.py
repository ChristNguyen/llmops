"""`llmops capacity`: replicas per workload and memory per GPU replica."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from llmops.capacity import (
    GIB,
    CapacityError,
    ModelPlan,
    ModelShape,
    SloTier,
    load_measurements,
    load_tasks,
    load_usage,
    plan,
    shape_from_gguf,
    shape_from_hf_config,
)
from llmops.catalog import Catalog, Deployment, Runtime
from llmops.native import native_home


def _root() -> Path:
    return Path(os.environ.get("LLMOPS_ROOT", Path.cwd()))


def _latest_measurements() -> Path | None:
    found = sorted((_root() / "docs" / "benchmarks").glob("capacity-*.json"))
    return found[-1] if found else None


def _plan_table(models: list[ModelPlan]) -> list[str]:
    out = [
        f"{'model':19} {'task':16} {'peak req/s':>10} {'per replica':>12} "
        f"{'at conc.':>8} {'load':>6}",
    ]
    for model in models:
        for line in model.lines:
            head = f"{model.model:19} {line.task.name:16} {line.peak_rate:10.2f}"
            if line.best is None:
                out.append(f"{head}  SLO not met ({line.reason})")
                continue
            out.append(
                f"{head} {line.best.requests_per_s:12.3f} {line.best.concurrency:8d} "
                f"{line.load:6.1f}"
            )
    out.append("")
    for model in models:
        count = "cannot be sized" if model.replicas is None else f"{model.replicas} replicas"
        out.append(f"{model.model:19} {count}")
    return out


def _shape(deployment: Deployment) -> ModelShape:
    folder = native_home() / "models" / deployment.artifact
    if deployment.runtime is Runtime.MLX:
        return shape_from_hf_config(folder)
    files = sorted(folder.glob("*.gguf"))
    if not files:
        raise CapacityError(f"no GGUF file in {folder}; run 'make models' first")
    return shape_from_gguf(files[0])


def _memory_table(catalog: Catalog, profile: str) -> list[str]:
    out = [
        f"{'deployment':24} {'weights':>8} {'KV/token':>9} {'state/seq':>10} "
        f"{'slots x context':>16} {'total':>8}",
    ]
    for d in catalog.deployments_for(profile):
        if not d.runtime.is_native:
            continue
        s = _shape(d)
        total = s.memory_bytes(d.parallel, d.context_per_slot)
        state = s.state_bytes_per_sequence / 2**20
        out.append(
            f"{d.name:24} {s.weights_bytes / GIB:7.2f}G {s.kv_bytes_per_token / 1024:7.0f}Ki "
            f"{state:8.1f}Mi {d.parallel:7d} x {d.context_per_slot:<6d} {total / GIB:7.2f}G"
        )
    return out


def _replica_report(args: argparse.Namespace) -> list[str]:
    measured = args.measurements or _latest_measurements()
    if measured is None:
        return ["Replicas: no measurements yet, run 'make capacity-bench' first."]
    workloads, factors = load_usage(args.usage)
    models = plan(
        workloads, load_tasks(args.tasks), load_measurements(measured), SloTier(args.tier),
        burst=factors.get("burst", 1.5), headroom=factors.get("headroom", 1.2),
        spare=int(factors.get("spare", 1)),
    )  # fmt: skip
    header = f"SLO tier: {args.tier}; measurements: {measured.name}; factors: {factors}"
    return [header, "", *_plan_table(models)]


def _cmd_capacity(catalog: Catalog, args: argparse.Namespace) -> int:
    report = [
        *_replica_report(args),
        "",
        "Memory per GPU replica (weights + slots x (context x KV/token + state/seq)):",
        *_memory_table(catalog, args.profile),
    ]
    sys.stdout.write("\n".join(report) + "\n")
    return 0


def register(add: Callable[[str, Any], argparse.ArgumentParser]) -> None:
    """Add the ``capacity`` subcommand."""
    command = add("capacity", _cmd_capacity)
    command.add_argument("--usage", type=Path, default=Path("capacity/usage.yaml"))
    command.add_argument("--tasks", type=Path, default=Path("capacity/tasks.yaml"))
    command.add_argument("--measurements", type=Path)
    command.add_argument("--tier", choices=[t.value for t in SloTier], default="demo")
