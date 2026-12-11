"""Task-shaped load test: the request rate each model sustains per task.

For every model and task pair, raise the number of concurrent requests until the
task's SLO breaks. By default the pairs are those in capacity/usage.yaml. Prompts
are sized to the task's token count, and outputs are forced to its length where the
server allows it (llama.cpp ``ignore_eos``). When a server stops early (MLX),
end-to-end latency is projected to the full length from the measured time per token.

Usage: python tests/performance/capacity_bench.py [--models chat-pro,...] [--tasks chat,rag]
       [--tier demo|production] [--quick]  (--models/--tasks measure every combination)
Result: docs/benchmarks/capacity-<timestamp>.json, read by `llmops capacity`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench import FILLER, Scenario, _command, one_request, run_level  # noqa: E402
from metrics import RequestResult, percentile  # noqa: E402
from platform_client import ROOT, load_platform  # noqa: E402

from llmops.capacity import Measurement, SloTier, Task, load_tasks, load_usage  # noqa: E402

logger = logging.getLogger("capacity")

# a fixed deployment per alias, so that canary weights and fallbacks cannot skew results
MODELS = {
    "chat-pro": "chat-pro::chat-pro-v1",
    "chat-default-metal": "chat-default-metal::chat-default-metal-v1",
    "chat-default": "chat-default::chat-default-v1",
}
LEVELS = (1, 2, 4, 8)
ASK = "Then write a long, detailed, numbered guide to operating it. Do not stop early."


async def filler_tokens(client: AsyncOpenAI, model: str) -> float:
    """Tokens per FILLER sentence for this model's tokenizer."""
    sizes = []
    for repeats in (1, 21):
        reply = await client.chat.completions.create(
            model=model, max_tokens=1, messages=[{"role": "user", "content": FILLER * repeats}]
        )
        sizes.append(reply.usage.prompt_tokens if reply.usage else 0)
    return (sizes[1] - sizes[0]) / 20


def scenario(task: Task, per_filler: float) -> Scenario:
    repeats = max(1, round(task.prompt_tokens / per_filler))

    def build(nonce: str) -> list[dict[str, str]]:
        # the nonce leads so that the prefix cache cannot answer from earlier requests
        return [{"role": "user", "content": f"[{nonce}] {FILLER * repeats}\n{ASK}"}]

    return Scenario(task.name, build, task.output_tokens, LEVELS,
                    extra={"extra_body": {"ignore_eos": True}})  # fmt: skip


def projected_e2e(r: RequestResult, target_tokens: int) -> float:
    """End-to-end latency had the server written ``target_tokens`` tokens."""
    if r.completion_tokens >= target_tokens or r.tpot is None:
        return r.e2e
    return r.ttft + r.tpot * (target_tokens - 1)


def measure(
    alias: str, task: Task, level: int, results: list[RequestResult], wall: float
) -> dict[str, Any]:
    good = [r for r in results if r.ok]
    gaps = [g for r in good for g in r.gaps]
    # rate at the task's own output length: stretch the wall time when outputs were short
    produced = sum(r.completion_tokens for r in good) or 1
    stretch = max(1.0, task.output_tokens * len(good) / produced)
    return {
        "model": alias, "task": task.name, "concurrency": level,
        "requests_per_s": len(good) / (wall * stretch) if wall else 0.0,
        "ttft_p95_s": percentile([r.ttft for r in good], 95),
        "itl_p95_s": percentile(gaps, 95),
        "e2e_p95_s": percentile([projected_e2e(r, task.output_tokens) for r in good], 95),
        "error_rate": (len(results) - len(good)) / len(results),
        "prompt_tokens_mean": sum(r.prompt_tokens for r in good) / max(1, len(good)),
        "output_tokens_mean": produced / max(1, len(good)),
    }  # fmt: skip


async def sweep(
    client: AsyncOpenAI, alias: str, task: Task, tier: SloTier, quick: bool
) -> list[dict[str, Any]]:
    model = MODELS[alias]
    plan = scenario(task, await filler_tokens(client, model))
    rows = []
    for level in LEVELS:
        # full rounds of `level` requests, or the last partial round lowers the rate
        count = level * max(2, 3 // level + 1) if quick else level * max(2, 6 // level)
        results, wall = await run_level(client, model, plan, level, count)
        row = measure(alias, task, level, results, wall)
        rows.append(row)
        misses = task.slo_for(tier).breaches(Measurement(**row))
        logger.info(
            "%-19s %-16s c=%d %.3f req/s ttft_p95=%.2fs itl_p95=%.0fms e2e_p95=%.1fs %s",
            alias, task.name, level, row["requests_per_s"], row["ttft_p95_s"],
            row["itl_p95_s"] * 1000, row["e2e_p95_s"], "; ".join(misses) or "meets SLO",
        )  # fmt: skip
        if misses or row["error_rate"]:
            break  # more concurrency only adds waiting
    return rows


Pair = tuple[str, Task]


async def run(pairs: list[Pair], tier: SloTier, quick: bool, save: Callable[[list], None]) -> None:
    """Sweep every pair, saving after each so that an interrupted run keeps its results."""
    platform = load_platform()
    async with httpx.AsyncClient(verify=platform.ssl_context(), timeout=900) as http:
        client = AsyncOpenAI(base_url=f"{platform.base_url}/v1", api_key=platform.master_key,
                             http_client=http, max_retries=0)  # fmt: skip
        rows: list[dict[str, Any]] = []
        warm: set[str] = set()
        for alias, task in pairs:
            if alias not in warm:
                first = replace(scenario(task, 25.0), max_tokens=8)
                await one_request(client, MODELS[alias], first, "warmup")
                warm.add(alias)
            rows.extend(await sweep(client, alias, task, tier, quick))
            save(rows)


def select_pairs(models: str | None, tasks: str | None) -> list[Pair]:
    """The requested model x task combinations, else the pairs of the usage file."""
    catalog = load_tasks(ROOT / "capacity" / "tasks.yaml")
    if models or tasks:
        wanted = [(m, t) for m in (models or ",".join(MODELS)).split(",")
                  for t in (tasks or ",".join(catalog)).split(",")]  # fmt: skip
    else:
        workloads, _ = load_usage(ROOT / "capacity" / "usage.yaml")
        wanted = list(dict.fromkeys((w.model, w.task) for w in workloads))
    if unknown := {m for m, _ in wanted if m not in MODELS} | {
        t for _, t in wanted if t not in catalog
    }:
        raise ValueError(f"unknown models or tasks: {sorted(unknown)}")
    return [(model, catalog[task]) for model, task in wanted]


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[capacity] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", help="aliases, comma separated")
    parser.add_argument("--tasks", help="task names, comma separated")
    parser.add_argument("--tier", choices=[t.value for t in SloTier], default="demo",
                        help="SLO used to stop raising concurrency")  # fmt: skip
    parser.add_argument("--quick", action="store_true", help="fewer requests per level")
    args = parser.parse_args()
    try:
        pairs = select_pairs(args.models, args.tasks)
    except ValueError as exc:
        parser.error(str(exc))

    stamp = time.strftime("%Y%m%d-%H%M%S")
    context = {
        "date": stamp,
        "power": _command(["pmset", "-g", "ps"]).splitlines()[0].strip(),
        "method": "closed loop at fixed concurrency through the gateway; stops at the first "
                  "level that breaks the SLO tier",
        "tier": args.tier,
        "quick": str(args.quick),
    }  # fmt: skip
    out = ROOT / "docs" / "benchmarks" / f"capacity-{stamp}.json"

    def save(rows: list[dict[str, Any]]) -> None:
        out.write_text(json.dumps({"context": context, "measurements": rows}, indent=1) + "\n")

    asyncio.run(run(pairs, SloTier(args.tier), args.quick, save))
    logger.info("written %s", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
