"""Streaming benchmark through the gateway: CPU pods vs Metal vs MLX.

Usage: python tests/performance/bench.py [--targets cpu,metal,mlx] [--quick]
Results: docs/benchmarks/results-<timestamp>.json and .md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform as host_platform
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from metrics import RequestResult, summarize  # noqa: E402
from platform_client import ROOT, Platform, load_platform, port_forward  # noqa: E402

logger = logging.getLogger("bench")

TARGETS = {
    # a specific deployment, so that the canary and fallbacks cannot skew results
    "cpu": "chat-default::chat-default-v1",
    "metal": "chat-default-metal::chat-default-metal-v1",
    "mlx": "chat-pro::chat-pro-v1",
}
PODS = 'namespace="llm-inference",container="llama-server"'
FILLER = (
    "The platform team maintains an inference gateway that routes requests to model "
    "servers, enforces quotas and records usage for every tenant. "
)
SYSTEM_PROMPT = "You are a careful enterprise assistant. " + FILLER * 20
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_orders",
            "description": "Search customer orders",
            "parameters": {
                "type": "object",
                "properties": {"customer": {"type": "string"}, "status": {"type": "string"}},
                "required": ["customer"],
            },
        },
    }
]

Messages = list[dict[str, str]]


@dataclass(frozen=True)
class Scenario:
    name: str
    build: Callable[[str], Messages]
    max_tokens: int
    levels: tuple[int, ...]
    requests_per_level: int = 8
    extra: dict[str, Any] = field(default_factory=dict)


def _user(text: str) -> Messages:
    return [{"role": "user", "content": text}]


# The nonce leads each prompt so that the prefix cache cannot serve it, except in
# the scenario that measures exactly that.
SCENARIOS = (
    Scenario("interactive-chat", lambda n: _user(f"[{n}] Explain what an API gateway does."),
             128, (1, 2, 4, 8), 16),
    Scenario("long-input", lambda n: _user(f"[{n}] {FILLER * 90}\nSummarise in one sentence."),
             64, (1, 4)),
    Scenario("long-output", lambda n: _user(f"[{n}] Write a detailed essay about queues."),
             400, (1, 4)),
    Scenario("repeated-system-prompt",
             lambda n: [{"role": "system", "content": SYSTEM_PROMPT}, *_user(f"[{n}] Hello.")],
             48, (1, 4)),
    Scenario("agent-tool-call", lambda n: _user(f"[{n}] Find open orders for customer ACME."),
             128, (1, 4), extra={"tools": TOOLS}),
    Scenario("rag-prompt",
             lambda n: _user(f"[{n}] Context:\n{FILLER * 30}\nQuestion: who records usage?"),
             96, (1, 4)),
    Scenario("burst", lambda n: _user(f"[{n}] Name three databases."), 64, (24,), 24),
)  # fmt: skip


async def one_request(
    client: AsyncOpenAI, model: str, scenario: Scenario, nonce: str
) -> RequestResult:
    started = time.perf_counter()
    first = last = 0.0
    gaps: list[float] = []
    usage = None
    try:
        stream = await client.chat.completions.create(
            model=model, messages=scenario.build(nonce), max_tokens=scenario.max_tokens,
            temperature=0, stream=True, stream_options={"include_usage": True}, **scenario.extra,
        )  # fmt: skip
        async for chunk in stream:
            usage = chunk.usage or usage
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta is None or not (delta.content or delta.tool_calls):
                continue
            now = time.perf_counter()
            if first:
                gaps.append(now - last)
            else:
                first = now
            last = now
    except Exception as exc:  # noqa: BLE001 - every failure is a data point
        return RequestResult(
            False, time.perf_counter() - started, error=f"{type(exc).__name__}: {exc}"[:200]
        )
    ended = time.perf_counter()
    return RequestResult(
        True, ended - started, (first or ended) - started,
        usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0, tuple(gaps),
    )  # fmt: skip


def _command(arguments: list[str]) -> str:
    return subprocess.run(arguments, capture_output=True, text=True, check=True).stdout


def footprint_gib(pid: str) -> float:
    """Dirty memory of a process, including its GPU (unified memory) buffers.

    It excludes clean file-backed pages such as a memory-mapped model, which RSS
    includes; RSS in turn misses the GPU buffers. Both are reported.
    """
    match = re.search(r"Footprint: ([\d.]+) (KB|MB|GB)", _command(["footprint", pid]))
    if not match:
        raise ValueError(f"no footprint for process {pid}")
    return float(match.group(1)) / {"KB": 1048576, "MB": 1024, "GB": 1}[match.group(2)]


class Sampler(threading.Thread):
    """Peak queue depth, CPU, memory and GPU utilisation while a level runs."""

    def __init__(self, prometheus: str) -> None:
        super().__init__(daemon=True)
        self._prometheus = prometheus
        self._halt = threading.Event()
        self.peaks: dict[str, float] = {}

    def _record(self, name: str, value: float) -> None:
        self.peaks[name] = max(value, self.peaks.get(name, 0.0))

    def _sample_cluster(self) -> None:
        queries = {
            "cpu_queue_depth": "sum(llamacpp:requests_deferred)",
            "cpu_pods_cores": f"sum(rate(container_cpu_usage_seconds_total{{{PODS}}}[30s]))",
            "cpu_pods_gib": f"sum(container_memory_working_set_bytes{{{PODS}}})/1073741824",
        }
        for name, query in queries.items():
            data = httpx.get(f"{self._prometheus}/api/v1/query", params={"query": query}, timeout=5)
            if result := data.json()["data"]["result"]:
                self._record(name, float(result[0]["value"][1]))

    def _sample_host(self) -> None:
        processes = _command(["ps", "-axo", "pid=,rss=,%cpu=,command="]).splitlines()
        for name, marker in (("metal", "llama-server"), ("mlx", "mlx_lm.server")):
            for line in processes:
                parts = line.split(None, 3)
                if len(parts) == 4 and marker in parts[3] and ".llmops" in parts[3]:
                    self._record(f"native_{name}_rss_gib", int(parts[1]) / 1048576)
                    self._record(f"native_{name}_footprint_gib", footprint_gib(parts[0]))
                    self._record(f"native_{name}_cpu_pct", float(parts[2]))
        gpu = _command(["ioreg", "-r", "-d", "1", "-c", "IOAccelerator"])
        if match := re.search(r'"Device Utilization %"=(\d+)', gpu):
            self._record("gpu_utilization_pct", float(match.group(1)))

    def run(self) -> None:
        while not self._halt.is_set():
            try:
                self._sample_cluster()
                self._sample_host()
            except (httpx.HTTPError, subprocess.SubprocessError, KeyError, ValueError) as exc:
                logger.debug("sample skipped: %s", exc)
            self._halt.wait(2)

    def stop(self) -> dict[str, float]:
        self._halt.set()
        self.join(timeout=10)
        return self.peaks


async def run_level(
    client: AsyncOpenAI, model: str, scenario: Scenario, concurrency: int, count: int
) -> tuple[list[RequestResult], float]:
    gate = asyncio.Semaphore(concurrency)

    async def bounded() -> RequestResult:
        async with gate:
            return await one_request(client, model, scenario, uuid.uuid4().hex[:12])

    started = time.perf_counter()
    results = await asyncio.gather(*(bounded() for _ in range(count)))
    return list(results), time.perf_counter() - started


async def run(
    platform: Platform, targets: list[str], quick: bool, prometheus: str
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    async with httpx.AsyncClient(verify=platform.ssl_context(), timeout=600) as http:
        client = AsyncOpenAI(
            base_url=f"{platform.base_url}/v1", api_key=platform.master_key,
            http_client=http, max_retries=0,
        )  # fmt: skip
        for target in targets:
            model = TARGETS[target]
            await one_request(client, model, SCENARIOS[0], "warmup")
            for scenario in SCENARIOS:
                for level in scenario.levels:
                    count = max(level, 4) if quick else max(level, scenario.requests_per_level)
                    sampler = Sampler(prometheus)
                    sampler.start()
                    results, wall = await run_level(client, model, scenario, level, count)
                    row = {
                        "target": target, "scenario": scenario.name, "concurrency": level,
                        **summarize(results, wall, slo_ttft=5.0, slo_e2e=60.0),
                        "resources": sampler.stop(),
                        "errors_seen": sorted({r.error for r in results if not r.ok})[:3],
                        "raw": [asdict(r) | {"gaps": len(r.gaps)} for r in results],
                    }  # fmt: skip
                    logger.info(
                        "%-6s %-24s c=%-2d ttft_p50=%.2fs e2e_p95=%.2fs out=%.1f tok/s err=%d",
                        target, scenario.name, level, row["ttft_p50_s"], row["e2e_p95_s"],
                        row["output_tokens_per_s"], row["errors"],
                    )  # fmt: skip
                    rows.append(row)
    return rows


def _memory_cell(target: str, resources: dict[str, float]) -> str:
    if target == "cpu":
        return f"{resources.get('cpu_pods_gib', 0):.1f}"
    rss = resources.get(f"native_{target}_rss_gib", 0)
    return f"{rss:.1f}/{resources.get(f'native_{target}_footprint_gib', 0):.1f}"


def markdown(rows: list[dict[str, Any]], context: dict[str, str]) -> str:
    head = ["# Benchmark results", ""] + [f"- {k}: {v}" for k, v in context.items()]
    columns = (  # noqa: SIM905 - a readable header row
        "target scenario c n err ttft_p50 ttft_p95 e2e_p50 e2e_p95 e2e_p99 tpot_ms "
        "itl_p95_ms out_tok/s req/s queue gpu% mem_gib"
    ).split()
    lines = ["", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for r in rows:
        res = r["resources"]
        memory = _memory_cell(r["target"], res)
        gpu = "-" if r["target"] == "cpu" else f"{res.get('gpu_utilization_pct', 0):.0f}"
        queue = f"{res.get('cpu_queue_depth', 0):.0f}" if r["target"] == "cpu" else "-"
        cells = [
            r["target"], r["scenario"], r["concurrency"], int(r["requests"]), int(r["errors"]),
            f"{r['ttft_p50_s']:.2f}", f"{r['ttft_p95_s']:.2f}", f"{r['e2e_p50_s']:.2f}",
            f"{r['e2e_p95_s']:.2f}", f"{r['e2e_p99_s']:.2f}", f"{r['tpot_mean_s'] * 1000:.0f}",
            f"{r['itl_p95_s'] * 1000:.0f}", f"{r['output_tokens_per_s']:.1f}",
            f"{r['requests_per_s']:.2f}", queue, gpu, memory,
        ]  # fmt: skip
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    return "\n".join(head + lines) + "\n"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="[bench] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", default="cpu,metal,mlx")
    parser.add_argument("--quick", action="store_true", help="few requests per level")
    args = parser.parse_args()
    targets = args.targets.split(",")
    if unknown := set(targets) - set(TARGETS):
        parser.error(f"unknown targets: {sorted(unknown)}")

    platform = load_platform()
    with port_forward("observability", "svc/kps-prometheus", 9090) as prometheus:
        rows = asyncio.run(run(platform, targets, args.quick, prometheus))

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = ROOT / "docs" / "benchmarks"
    out.mkdir(parents=True, exist_ok=True)
    context = {
        "date": stamp,
        "power": _command(["pmset", "-g", "ps"]).splitlines()[0].strip(),
        "host": f"{host_platform.machine()} macOS {host_platform.mac_ver()[0]}",
        "cpu target": "llama.cpp 1.1.1 in a pod, Qwen3.5-2B Q4_K_M, 2 CPU, 2 slots",
        "metal target": "llama.cpp 1.1.1 native, same GGUF, GPU offload, 4 slots",
        "mlx target": "mlx_lm 0.32.2 native, Qwen3.5-9B 4-bit (a larger, different model)",
        "path": "client -> Envoy (TLS) -> LiteLLM -> backend, streaming",
        "note": "percentiles come from small samples (see n); platform services share the VM CPUs",
        "mem_gib": "cpu: working set of all inference pods; native: RSS/physical footprint",
    }
    (out / f"results-{stamp}.json").write_text(
        json.dumps({"context": context, "rows": rows}, indent=1)
    )
    (out / f"results-{stamp}.md").write_text(markdown(rows, context))
    logger.info("written docs/benchmarks/results-%s.{json,md}", stamp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
