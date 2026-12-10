"""Prometheus exporter for the Apple GPU, which has no DCGM equivalent.

Reads the accelerator statistics macOS publishes in the I/O registry; this needs
no root. It listens on loopback only, like the native model servers.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logger = logging.getLogger(__name__)

_COMMAND = ("/usr/sbin/ioreg", "-r", "-d", "1", "-c", "IOAccelerator")


class GpuStatsError(RuntimeError):
    """The I/O registry did not report the expected GPU statistics."""


@dataclass(frozen=True)
class GpuStats:
    utilization: float
    memory_in_use_bytes: int
    memory_allocated_bytes: int


def _read_ioreg() -> str:
    return subprocess.run(_COMMAND, capture_output=True, text=True, check=True, timeout=10).stdout


def _statistic(text: str, name: str) -> int:
    match = re.search(rf'"{re.escape(name)}"=(\d+)', text)
    if match is None:
        raise GpuStatsError(f"ioreg reports no {name!r}")
    return int(match.group(1))


def parse(text: str) -> GpuStats:
    """Extract the statistics of the first accelerator from ``ioreg`` output."""
    return GpuStats(
        utilization=_statistic(text, "Device Utilization %") / 100,
        memory_in_use_bytes=_statistic(text, "In use system memory"),
        memory_allocated_bytes=_statistic(text, "Alloc system memory"),
    )


def exposition(stats: GpuStats) -> str:
    """The Prometheus text format for one reading."""
    metrics = (
        ("llmops_gpu_utilization_ratio", "GPU busy share", stats.utilization),
        ("llmops_gpu_memory_in_use_bytes", "Unified memory in use", stats.memory_in_use_bytes),
        ("llmops_gpu_memory_allocated_bytes", "Unified memory allocated",
         stats.memory_allocated_bytes),
    )  # fmt: skip
    return "".join(
        f"# HELP {name} {help_}\n# TYPE {name} gauge\n{name} {value}\n"
        for name, help_, value in metrics
    )


def handler(read: Callable[[], str]) -> type[BaseHTTPRequestHandler]:
    """A request handler serving ``/metrics`` from the given ioreg reader."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                body = exposition(parse(read())).encode()
            except (OSError, subprocess.SubprocessError, GpuStatsError) as exc:
                logger.error("cannot read GPU statistics: %s", exc)
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            """Scrapes every few seconds are not worth a log line."""

    return Handler


def serve(port: int, host: str = "127.0.0.1") -> None:
    """Block and serve metrics until the process is stopped."""
    with ThreadingHTTPServer((host, port), handler(_read_ioreg)) as server:
        logger.info("GPU metrics on http://%s:%d/metrics", host, port)
        server.serve_forever()


if __name__ == "__main__":  # launchd runs this file directly, outside the package
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    serve(int(sys.argv[1]))
