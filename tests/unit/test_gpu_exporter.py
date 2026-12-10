import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest

from llmops.gpu_exporter import GpuStats, GpuStatsError, handler, parse

SAMPLE = (
    '"PerformanceStatistics" = {"Alloc system memory"=10423255040,'
    '"Device Utilization %"=21,"In use system memory"=442499072}'
)


def test_parse_reads_utilization_and_memory():
    assert parse(SAMPLE) == GpuStats(0.21, 442499072, 10423255040)


def test_missing_statistic_is_an_error():
    with pytest.raises(GpuStatsError, match="Device Utilization"):
        parse("{}")


def _get(read, path="/metrics"):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(read)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            return httpx.get(f"http://127.0.0.1:{server.server_port}{path}", trust_env=False)
        finally:
            server.shutdown()


def test_metrics_endpoint_serves_gauges():
    response = _get(lambda: SAMPLE)
    assert response.status_code == 200
    assert "llmops_gpu_utilization_ratio 0.21\n" in response.text


def test_unreadable_gpu_is_a_failed_scrape_not_a_zero():
    assert _get(lambda: "").status_code == 503
    assert _get(lambda: SAMPLE, "/other").status_code == 404
