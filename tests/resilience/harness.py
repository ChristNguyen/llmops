"""Probe the public API continuously while a fault is injected."""

from __future__ import annotations

import contextlib
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import httpx
from platform_client import Platform

QUESTION = [{"role": "user", "content": "Reply with the word ok."}]


@dataclass
class Observation:
    total: int = 0
    failed: int = 0
    statuses: Counter[str] = field(default_factory=Counter)
    served_by: Counter[str] = field(default_factory=Counter)
    latencies: list[float] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        ordered = sorted(self.latencies)
        return {
            "requests": self.total,
            "failed": self.failed,
            "availability": round(1 - self.failed / self.total, 4) if self.total else None,
            "statuses": dict(self.statuses),
            "served_by": dict(self.served_by),
            "latency_max_s": round(ordered[-1], 2) if ordered else None,
            "latency_p50_s": round(ordered[len(ordered) // 2], 2) if ordered else None,
        }


def send(client: httpx.Client, model: str, observation: Observation) -> None:
    started = time.perf_counter()
    try:
        response = client.post(
            "/v1/chat/completions",
            json={"model": model, "messages": QUESTION, "max_tokens": 3, "temperature": 0},
        )
        status = str(response.status_code)
        served = response.headers.get("x-litellm-model-id", "")
    except httpx.HTTPError as exc:
        status, served = type(exc).__name__, ""
    observation.total += 1
    observation.statuses[status] += 1
    if status == "200":
        observation.served_by[served] += 1
        observation.latencies.append(time.perf_counter() - started)
    else:
        observation.failed += 1


@contextlib.contextmanager
def probing(platform: Platform, model: str, interval: float = 0.5) -> Iterator[Observation]:
    """Send one request after another in the background for the block's duration."""
    observation = Observation()
    stop = threading.Event()

    def loop() -> None:
        with platform.http(platform.key("research-agents"), timeout=120) as client:
            while not stop.is_set():
                send(client, model, observation)
                stop.wait(interval)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield observation
    finally:
        stop.set()
        thread.join(timeout=150)


def wait_until(condition: Callable[[], bool], timeout: float = 300, interval: float = 1) -> float:
    """Seconds until ``condition`` holds.

    Raises:
        TimeoutError: if it never does.
    """
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        if condition():
            return round(time.monotonic() - started, 1)
        time.sleep(interval)
    raise TimeoutError(f"condition not met within {timeout}s")
