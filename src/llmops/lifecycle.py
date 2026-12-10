"""Model lifecycle commands: release gate, retrieval, training data and cost."""

from __future__ import annotations

import argparse
import json
import logging
import os
import ssl
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

from llmops import cost, evaluation, finetune, rag
from llmops.catalog import Catalog
from llmops.gateway_client import GatewayClient

logger = logging.getLogger("llmops")
GATEWAY_URL = "https://api.llmops.localhost:8443"


def _root() -> Path:
    return Path(os.environ.get("LLMOPS_ROOT", Path.cwd()))


@contextmanager
def _gateway(base_url: str) -> Iterator[GatewayClient]:
    """An authenticated client; the key comes from the environment or ``.secrets``."""
    key = os.environ.get("LLMOPS_API_KEY") or (
        (_root() / ".secrets" / "key-research-agents").read_text("utf-8").strip()
    )
    verify: ssl.SSLContext | bool = True
    if base_url == GATEWAY_URL:
        verify = ssl.create_default_context(cafile=str(_root() / ".certs" / "ca.crt"))
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(base_url=base_url, headers=headers, verify=verify, timeout=180) as client:
        yield GatewayClient(client)


def _cmd_eval(catalog: Catalog, args: argparse.Namespace) -> int:
    suite = evaluation.load_suite(args.suite, _root() / "prompts")
    with _gateway(args.base_url) as client:
        report = evaluation.evaluate(suite, args.model, client)
    for case in report.cases:
        verdict = "pass" if case.passed else "FAIL " + "; ".join(case.failed_checks)
        logger.info("%-24s %s", case.id, verdict)
    logger.info(
        "%s on %s: %s (pass rate %.0f%%, p95 %ss)", report.suite, report.model,
        "PASSED" if report.passed else "FAILED", report.pass_rate * 100, report.p95_seconds,
    )  # fmt: skip
    if args.output:
        args.output.write_text(json.dumps(report.as_dict(), indent=1), encoding="utf-8")
    return 0 if report.passed else 1


def _cmd_cost(catalog: Catalog, args: argparse.Namespace) -> int:
    results = args.results or max((_root() / "docs" / "benchmarks").glob("results-*.json"))
    lines = [f"{'target':8} {'best scenario':24} {'tok/s':>7} {'cost per 1M output tokens':>26}"]
    for item in cost.costs(results, args.hourly_price, args.busy_share):
        t = item.throughput
        scenario = f"{t.scenario} x{t.concurrency}"
        lines.append(
            f"{t.target:8} {scenario:24} {t.output_tokens_per_s:7.0f} "
            f"{item.per_million_output_tokens:26.3f}"
        )
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


@contextmanager
def _vector_store() -> Iterator[rag.PgVectorStore]:
    import psycopg  # only the retrieval commands need a database driver

    port = os.environ.get("LLMOPS_PG_PORT", "5432")
    with psycopg.connect(host="127.0.0.1", port=port, dbname="rag", user="rag") as connection:
        yield rag.PgVectorStore(connection)


def _cmd_rag(catalog: Catalog, args: argparse.Namespace) -> int:
    with _gateway(args.base_url) as client, _vector_store() as store:
        if args.action == "index":
            files = sorted((_root() / "docs").rglob("*.md"))
            logger.info("indexed %d chunks", rag.ingest(files, _root(), client, store))
            return 0
        found = rag.retrieve(args.question, client, client, store)
        if not found:
            raise rag.RagError("the index is empty; run 'make rag-index' first")
        context = "\n\n".join(f"[{c.source}]\n{c.text}" for c in found)
        messages = [
            {"role": "system", "content": "Answer only from the passages and name the file."},
            {"role": "user", "content": f"{context}\n\nQuestion: {args.question}"},
        ]
        answer = client.complete(args.model, messages, 300)
    sources = ", ".join(dict.fromkeys(c.source for c in found))
    sys.stdout.write(f"{answer.text}\n\nSources: {sources}\n")
    return 0


def _cmd_finetune_data(catalog: Catalog, args: argparse.Namespace) -> int:
    dataset = finetune.build(_root() / "finetune" / "facts.yaml", args.output)
    logger.info("%d training and %d validation examples", dataset.train, dataset.valid)
    return 0


def register(add: Callable[[str, Any], argparse.ArgumentParser]) -> None:
    """Add the lifecycle subcommands to the command-line parser."""
    gate = add("eval", _cmd_eval)
    gate.add_argument("--model", required=True)
    gate.add_argument("--suite", type=Path, default=Path("evals/release-gate.yaml"))
    gate.add_argument("--base-url", default=GATEWAY_URL)
    gate.add_argument("--output", type=Path)
    price = add("cost", _cmd_cost)
    price.add_argument("--hourly-price", type=float, required=True)
    price.add_argument("--busy-share", type=float, default=1.0)
    price.add_argument("--results", type=Path)
    retrieval = add("rag", _cmd_rag)
    retrieval.add_argument("action", choices=["index", "ask"])
    retrieval.add_argument("question", nargs="?", default="")
    retrieval.add_argument("--model", default="chat-pro")
    retrieval.add_argument("--base-url", default=GATEWAY_URL)
    add("finetune-data", _cmd_finetune_data).add_argument("--output", type=Path, required=True)
