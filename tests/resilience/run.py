"""Controlled failure scenarios. Every scenario restores what it breaks.

Usage: python tests/resilience/run.py [name ...]
Report: docs/runbooks/failure-recovery-report.{json,md}
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import Observation, probing, send, wait_until  # noqa: E402
from platform_client import (  # noqa: E402
    ROOT,
    Platform,
    kubectl,
    load_platform,
    port_forward,
    prometheus_query,
)

logger = logging.getLogger("resilience")
INFERENCE = "llm-inference"
Result = dict[str, Any]


def _user(content: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": content}]


def ready(namespace: str, deployment: str) -> int:
    value = kubectl("-n", namespace, "get", "deploy", deployment,
                    "-o", "jsonpath={.status.readyReplicas}")  # fmt: skip
    return int(value or 0)


def pods(namespace: str, selector: str) -> list[str]:
    return kubectl("-n", namespace, "get", "pods", "-l", selector,
                   "--field-selector=status.phase=Running", "-o", "name").split()  # fmt: skip


def replaced(namespace: str, deployment: str, old: str, replicas: int) -> Callable[[], bool]:
    def check() -> bool:
        current = pods(namespace, f"llmops.io/deployment={deployment}")
        return old not in current and ready(namespace, deployment) >= replicas

    return check


def delete_one_of_two_replicas(platform: Platform) -> Result:
    """chat-small has two replicas: losing one should be invisible to callers."""
    victim = pods(INFERENCE, "llmops.io/deployment=chat-small-v1")[0]
    with probing(platform, "chat-small") as seen:
        time.sleep(3)
        kubectl("-n", INFERENCE, "delete", victim, "--wait=false")
        recovery = wait_until(replaced(INFERENCE, "chat-small-v1", victim, 2))
    return {"recovery_s": recovery, **seen.summary()}


def delete_single_replica(platform: Platform) -> Result:
    """chat-default-v1 has one replica: requests must move to v2 or the fallback."""
    victim = pods(INFERENCE, "llmops.io/deployment=chat-default-v1")[0]
    with probing(platform, "chat-default") as seen:
        time.sleep(3)
        kubectl("-n", INFERENCE, "delete", victim, "--grace-period=0", "--force")
        recovery = wait_until(replaced(INFERENCE, "chat-default-v1", victim, 1))
        time.sleep(5)
    return {"recovery_s": recovery, **seen.summary()}


def _agent_pid(label: str) -> int:
    listing = subprocess.run(["launchctl", "list"], capture_output=True, text=True, check=True)
    for line in listing.stdout.splitlines():
        pid, _, name = line.split("\t")
        if name == label and pid != "-":
            return int(pid)
    raise RuntimeError(f"{label} is not running")


def _native_up() -> None:
    subprocess.run([str(ROOT / "scripts" / "native.sh"), "up"], check=True, capture_output=True)


def stop_native_endpoint(platform: Platform) -> Result:
    """The MLX server disappears: chat-pro must fall back to the Metal model."""
    plist = Path.home() / "Library" / "LaunchAgents" / "io.llmops.chat-pro-v1.plist"
    domain = f"gui/{os.getuid()}"
    try:
        with probing(platform, "chat-pro", interval=1) as seen:
            time.sleep(4)
            subprocess.run(["launchctl", "bootout", f"{domain}/io.llmops.chat-pro-v1"], check=True)
            time.sleep(20)
            subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)

            def back() -> bool:
                return any("chat-pro-v1" in k for k in _fresh(platform, "chat-pro").served_by)

            recovery = wait_until(back, timeout=240, interval=3)
    finally:
        _native_up()
    return {"recovery_after_restart_s": recovery, **seen.summary()}


def _fresh(platform: Platform, model: str) -> Observation:
    observation = Observation()
    with platform.http(platform.key("research-agents"), timeout=120) as client:
        send(client, model, observation)
    return observation


def crash_native_backend(platform: Platform) -> Result:
    """SIGKILL the Metal server: launchd must restart it."""
    label = "io.llmops.chat-default-metal-v1"
    old = _agent_pid(label)
    with probing(platform, "chat-default-metal") as seen:
        time.sleep(3)
        os.kill(old, signal.SIGKILL)

        def restarted() -> bool:
            served = _fresh(platform, "chat-default-metal").served_by
            return any("metal" in k for k in served) and _agent_pid(label) != old

        recovery = wait_until(restarted, timeout=180)
    return {"recovery_s": recovery, **seen.summary()}


def hung_backend(platform: Platform) -> Result:
    """SIGSTOP the Metal server: it accepts connections but never answers."""
    pid = _agent_pid("io.llmops.chat-default-metal-v1")
    observation = Observation()
    os.kill(pid, signal.SIGSTOP)
    try:
        with platform.http(platform.key("research-agents"), timeout=290) as client:
            for _ in range(4):
                send(client, "chat-default-metal", observation)
    finally:
        os.kill(pid, signal.SIGCONT)
    return observation.summary()


def restart_gateway(platform: Platform) -> Result:
    with probing(platform, "chat-small", interval=0.25) as seen:
        time.sleep(3)
        started = time.monotonic()
        kubectl("-n", "llm-gateway", "rollout", "restart", "deploy/litellm")
        kubectl("-n", "llm-gateway", "rollout", "status", "deploy/litellm", "--timeout=600s")
        elapsed = round(time.monotonic() - started, 1)
        time.sleep(5)
    return {"rollout_s": elapsed, **seen.summary()}


def interrupted_stream(platform: Platform) -> Result:
    """Closing a stream early must cancel generation on the server."""
    with port_forward("observability", "svc/kps-prometheus", 9090) as prometheus:

        def busy() -> float:
            rows = prometheus_query(prometheus, "sum(llamacpp:requests_processing)")
            return float(rows[0]["value"][1]) if rows else 0.0

        tokens = "sum(llamacpp:tokens_predicted_total)"
        before = float(prometheus_query(prometheus, tokens)[0]["value"][1])
        with platform.http(platform.key("research-agents")) as client:
            body = {"model": "chat-small", "stream": True, "max_tokens": 1500,
                    "messages": _user("Write a very long story.")}  # fmt: skip
            with client.stream("POST", "/v1/chat/completions", json=body) as response:
                for count, _ in enumerate(response.iter_lines()):
                    if count == 20:
                        break
        time.sleep(35)  # two scrape intervals
        generated = float(prometheus_query(prometheus, tokens)[0]["value"][1]) - before
        return {"requested_max_tokens": 1500, "tokens_generated": generated,
                "requests_still_processing": busy()}  # fmt: skip


def concurrency_exhaustion(platform: Platform) -> Result:
    """More simultaneous requests than slots: they queue, and KEDA adds a replica."""

    def ask(_: int) -> int:
        with platform.http(platform.key("research-agents"), timeout=600) as client:
            body = {"model": "chat-small", "max_tokens": 200,
                    "messages": _user("List twenty animals with a fact each.")}  # fmt: skip
            return client.post("/v1/chat/completions", json=body).status_code

    peak_replicas = 0
    with port_forward("observability", "svc/kps-prometheus", 9090) as prometheus:
        peak_queue = 0.0
        started = time.monotonic()
        with ThreadPoolExecutor(24) as pool:
            futures = [pool.submit(ask, i) for i in range(96)]
            while not all(f.done() for f in futures):
                rows = prometheus_query(
                    prometheus,
                    'sum(llamacpp:requests_deferred{llmops_io_deployment="chat-small-v1"})',
                )
                peak_queue = max(peak_queue, float(rows[0]["value"][1]) if rows else 0)
                peak_replicas = max(peak_replicas, ready(INFERENCE, "chat-small-v1"))
                time.sleep(3)
        statuses = [f.result() for f in futures]
    return {"requests": len(statuses), "succeeded": statuses.count(200),
            "statuses": {str(s): statuses.count(s) for s in set(statuses)},
            "duration_s": round(time.monotonic() - started, 1),
            "peak_queued": peak_queue, "peak_ready_replicas": peak_replicas}  # fmt: skip


def invalid_model_deployment(platform: Platform) -> Result:
    """A deployment with a wrong checksum must never serve; old pods keep serving."""
    patch = json.dumps([{"op": "replace",
                         "path": "/spec/template/spec/initContainers/0/command/4",
                         "value": "Qwen3.5-0.8B-Q8_0.gguf=" + "0" * 64}])  # fmt: skip
    with probing(platform, "chat-small") as seen:
        kubectl("-n", INFERENCE, "patch", "deploy", "chat-small-v1", "--type=json", "-p", patch)
        try:

            def rejected() -> bool:
                listing = kubectl(
                    "-n", INFERENCE, "get", "pods", "-l", "llmops.io/deployment=chat-small-v1"
                )
                return "Init:Error" in listing or "Init:CrashLoop" in listing

            detected = wait_until(rejected, timeout=240, interval=3)
            time.sleep(15)
            started = time.monotonic()
            kubectl("-n", INFERENCE, "rollout", "undo", "deploy/chat-small-v1")
            kubectl("-n", INFERENCE, "rollout", "status", "deploy/chat-small-v1", "--timeout=300s")
            rollback = round(time.monotonic() - started, 1)
        except BaseException:
            kubectl("-n", INFERENCE, "rollout", "undo", "deploy/chat-small-v1", check=False)
            raise
    return {"detected_after_s": detected, "rollback_s": rollback, **seen.summary()}


def cache_outage(platform: Platform) -> Result:
    """Valkey (rate-limit counters) goes away for 30 seconds."""
    try:
        with probing(platform, "chat-small") as seen:
            time.sleep(3)
            kubectl("-n", "platform-data", "scale", "deploy/valkey", "--replicas=0")
            time.sleep(30)
            kubectl("-n", "platform-data", "scale", "deploy/valkey", "--replicas=1")
            recovery = wait_until(lambda: ready("platform-data", "valkey") == 1)
            time.sleep(10)
    finally:
        kubectl("-n", "platform-data", "scale", "deploy/valkey", "--replicas=1")
    return {"restart_s": recovery, **seen.summary()}


def database_restart(platform: Platform) -> Result:
    """The single PostgreSQL instance is deleted."""

    def healthy() -> bool:
        return kubectl("-n", "platform-data", "get", "cluster.postgresql.cnpg.io/pg",
                       "-o", "jsonpath={.status.readyInstances}") == "1"  # fmt: skip

    with probing(platform, "chat-small") as seen:
        time.sleep(3)
        kubectl("-n", "platform-data", "delete", "pod", "pg-1", "--wait=false")
        time.sleep(5)
        recovery = wait_until(healthy, timeout=400, interval=3)
        time.sleep(10)
    return {"database_recovery_s": recovery, **seen.summary()}


def _make(target: str, stdin: str | None = None) -> None:
    result = subprocess.run(
        ["make", "-C", str(ROOT), target], input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"make {target} failed: {result.stderr[-300:]}")


def _served(platform: Platform, requests: int = 40) -> dict[str, int]:
    observation = Observation()
    with platform.http(platform.key("research-agents"), timeout=120) as client:
        for _ in range(requests):
            send(client, "chat-default", observation)
    return dict(observation.served_by)


def promote_and_roll_back(platform: Platform) -> Result:
    """Move chat-default traffic to v2 through the catalog, then revert it."""
    catalog = ROOT / "models" / "catalog" / "catalog.yaml"
    original = catalog.read_text(encoding="utf-8")
    promoted = original.replace(
        "{deployment: chat-default-v1, weight: 90}", "{deployment: chat-default-v1, weight: 10}"
    ).replace(
        "{deployment: chat-default-v2, weight: 10}", "{deployment: chat-default-v2, weight: 90}"
    )
    if promoted == original:
        raise RuntimeError("catalog weights are not the expected 90/10")
    before = _served(platform)
    try:
        started = time.monotonic()
        catalog.write_text(promoted, encoding="utf-8")
        _make("render")
        _make("deploy")
        promote = round(time.monotonic() - started, 1)
        after = _served(platform)
    finally:
        started = time.monotonic()
        catalog.write_text(original, encoding="utf-8")
        _make("render")
        _make("deploy")
        rollback = round(time.monotonic() - started, 1)
    return {"served_before": before, "served_after_promotion": after,
            "served_after_rollback": _served(platform), "promote_s": promote,
            "rollback_s": rollback}  # fmt: skip


def backup_and_restore(platform: Platform) -> Result:
    """A key created after the backup must be gone after the restore; others work."""
    started = time.monotonic()
    _make("backup")
    backup = round(time.monotonic() - started, 1)
    marker = f"sk-marker-{int(time.time())}"
    with platform.admin() as admin:
        body = {"key": marker, "key_alias": marker[3:], "models": ["chat-small"]}
        admin.post("/key/generate", json=body).raise_for_status()

    def status(key: str) -> int:
        with platform.http(key) as client:
            return client.get("/v1/models").status_code

    marker_before = status(marker)
    started = time.monotonic()
    _make("restore", stdin="llmops\n")
    restore = round(time.monotonic() - started, 1)
    wait_until(lambda: status(platform.key("research-agents")) == 200, timeout=300, interval=3)
    return {"backup_s": backup, "restore_s": restore, "marker_key_before_restore": marker_before,
            "marker_key_after_restore": status(marker),
            "tenant_key_after_restore": status(platform.key("research-agents"))}  # fmt: skip


SCENARIOS: tuple[Callable[[Platform], Result], ...] = (
    delete_one_of_two_replicas,
    delete_single_replica,
    crash_native_backend,
    stop_native_endpoint,
    hung_backend,
    restart_gateway,
    interrupted_stream,
    concurrency_exhaustion,
    invalid_model_deployment,
    cache_outage,
    database_restart,
    promote_and_roll_back,
    backup_and_restore,
)


def alerts_fired(since: float) -> list[str]:
    """Names of the alerts that were firing at any point after ``since``."""
    with port_forward("observability", "svc/kps-prometheus", 9090) as prometheus:
        response = httpx.get(
            f"{prometheus}/api/v1/query_range",
            params={
                "query": 'ALERTS{alertstate="firing", alertname!="Watchdog"}',
                "start": since,
                "end": time.time(),
                "step": 15,
            },
            timeout=30,
        )
    response.raise_for_status()
    return sorted({row["metric"]["alertname"] for row in response.json()["data"]["result"]})


def markdown(report: dict[str, Result]) -> str:
    lines = ["# Failure recovery report", "",
             "Pod and process level faults on one machine. These results say nothing about",
             "node, zone or hardware failure: all nodes share one laptop.", ""]  # fmt: skip
    for name, result in report.items():
        doc = next(s.__doc__ for s in SCENARIOS if s.__name__ == name) or ""
        lines += [f"## {name}", "", doc.strip(), "", "| measure | value |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in result.items()]
        lines.append("")
    return "\n".join(lines)


def main(names: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="[resilience] %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    platform = load_platform()
    path = ROOT / "docs" / "runbooks" / "failure-recovery-report.json"
    report: dict[str, Result] = json.loads(path.read_text()) if names and path.is_file() else {}
    failed = False
    for scenario in SCENARIOS:
        if names and scenario.__name__ not in names:
            continue
        logger.info("running %s", scenario.__name__)
        since = time.time()
        try:
            report[scenario.__name__] = scenario(platform)
        except Exception as exc:  # noqa: BLE001 - record and continue with the next fault
            report[scenario.__name__] = {"scenario_error": f"{type(exc).__name__}: {exc}"[:300]}
            failed = True
        time.sleep(15)  # let cooldowns expire and alert rules evaluate
        report[scenario.__name__]["alerts_fired"] = alerts_fired(since)
        logger.info("%s", report[scenario.__name__])
        path.write_text(json.dumps(report, indent=1))
        path.with_suffix(".md").write_text(markdown(report))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
