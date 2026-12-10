"""Prompt privacy, network isolation and exposure."""

from __future__ import annotations

import json
import socket
import subprocess
import time
import uuid

import httpx
import pytest
from platform_client import Platform, kubectl, port_forward

NATIVE_HOST = "192.168.5.2"


def _canary_request(platform: Platform) -> str:
    canary = f"canary-{uuid.uuid4().hex}"
    platform.openai(platform.key("research-agents")).chat.completions.create(
        model="chat-small",
        messages=[{"role": "user", "content": f"Repeat this exact code: {canary}"}],
        max_tokens=60,
        temperature=0,
    )
    return canary


@pytest.fixture(scope="module")
def canary(platform: Platform) -> str:
    value = _canary_request(platform)
    time.sleep(45)  # log shipping, span export and batched spend writes
    return value


def test_prompt_is_not_in_container_logs(canary: str) -> None:
    for namespace in ("llm-gateway", "llm-inference", "envoy-gateway-system"):
        for pod in kubectl("-n", namespace, "get", "pods", "-o", "name").split():
            logs = kubectl("-n", namespace, "logs", pod, "--all-containers", "--since=10m")
            assert canary not in logs, f"{namespace}/{pod}"


def test_prompt_is_not_in_loki(canary: str) -> None:
    with port_forward("observability", "svc/loki", 3100) as url:

        def count(selector: str) -> int:
            response = httpx.get(
                f"{url}/loki/api/v1/query_range",
                params={"query": selector, "since": "15m", "limit": 50},
                timeout=60,
            )
            response.raise_for_status()
            return sum(len(s["values"]) for s in response.json()["data"]["result"])

        # guard against a vacuous pass: the pipeline must be delivering these logs
        assert count('{k8s_namespace_name="llm-gateway"}') > 0
        assert count(f'{{k8s_namespace_name=~".+"}} |= "{canary}"') == 0


def test_prompt_is_not_in_traces(canary: str) -> None:
    with port_forward("observability", "svc/tempo", 3200) as url:
        found = (
            httpx.get(
                f"{url}/api/search",
                params={"tags": "service.name=litellm", "limit": 50},
                timeout=60,
            )
            .json()
            .get("traces", [])
        )
        assert found, "no gateway traces: the check would be vacuous"
        for trace in found:
            body = httpx.get(f"{url}/api/traces/{trace['traceID']}", timeout=60).text
            assert canary not in body, trace["traceID"]


def test_prompt_is_not_in_the_gateway_database(canary: str) -> None:
    def sql(statement: str) -> str:
        return kubectl(
            "-n", "platform-data", "exec", "pg-1", "-c", "postgres", "--",
            "psql", "-d", "litellm", "-tAc", statement,
        ).strip()  # fmt: skip

    assert int(sql('select count(*) from "LiteLLM_SpendLogs"')) > 0
    matches = sql(f"select count(*) from \"LiteLLM_SpendLogs\" s where s::text like '%{canary}%'")
    assert matches == "0"


def _probe(namespace: str, labels: str, url: str) -> str:
    """HTTP status seen from a short-lived pod, '000' if the connection fails."""
    name = f"probe-{uuid.uuid4().hex[:8]}"
    # the pause lets the pod's network policy be programmed before the request
    curl = f"sleep 3; curl -s -m 6 -o /dev/null -w '%{{http_code}}' {url}; true"
    spec = {
        "spec": {
            "automountServiceAccountToken": False,
            "securityContext": {
                "runAsNonRoot": True,
                "runAsUser": 65532,
                "seccompProfile": {"type": "RuntimeDefault"},
            },
            "containers": [
                {
                    "name": name,
                    "image": "curlimages/curl:8.24.0",
                    "command": ["sh", "-c", curl],
                    "securityContext": {
                        "allowPrivilegeEscalation": False,
                        "capabilities": {"drop": ["ALL"]},
                    },
                }
            ],
        }
    }
    kubectl("-n", namespace, "run", name, "--image=curlimages/curl:8.24.0", "--restart=Never",
            f"--labels={labels}", f"--overrides={json.dumps(spec)}")  # fmt: skip
    try:
        kubectl("-n", namespace, "wait", "--for=jsonpath={.status.phase}=Succeeded",
                f"pod/{name}", "--timeout=120s")  # fmt: skip
        return kubectl("-n", namespace, "logs", name).strip()[-3:]
    finally:
        kubectl("-n", namespace, "delete", "pod", name, "--wait=false")


@pytest.mark.parametrize(
    "url",
    [
        "https://huggingface.co/",
        f"http://{NATIVE_HOST}:18081/health",
        "http://litellm.llm-gateway.svc.cluster.local:4000/health/liveliness",
    ],
)
def test_inference_pods_have_no_egress_beyond_the_model_store(url: str) -> None:
    assert _probe("llm-inference", "app.kubernetes.io/name=llama-server", url) == "000"


@pytest.mark.parametrize("namespace", ["default", "observability"])
def test_other_namespaces_cannot_reach_the_macos_host(namespace: str) -> None:
    assert _probe(namespace, "app=probe", f"http://{NATIVE_HOST}:18082/health") == "000"


def test_native_servers_are_not_reachable_from_the_lan() -> None:
    result = subprocess.run(
        ["ipconfig", "getifaddr", "en0"], capture_output=True, text=True, check=False
    )
    address = result.stdout.strip()
    if not address:
        pytest.skip("no LAN address on en0")
    for port in (18081, 18082, 8443):
        with socket.socket() as sock:
            sock.settimeout(3)
            assert sock.connect_ex((address, port)) != 0, f"port {port} is open on {address}"
